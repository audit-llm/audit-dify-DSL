#!/usr/bin/env python3
"""把 DSL 中 openai_api_compatible 的 LLM 引用改成后端模型中转的别名（默认全部改为 audit-llm）。

配合后端「模型管理 → 别名路由」使用：Dify 里注册指向中转的别名模型，真实模型由别名决定。
覆盖 LLM 节点的 model 以及工具节点（如 rookie_text2data）参数里的模型选择器。
按场景拆分别名时用 --map 按文件名指定：
    python3 scripts/retarget_llm_model.py --env prod --map '数据分析*=audit-analysis' --map '法律法规*=audit-legal'

environments/ 下是各环境的导出快照，本脚本不会改写它们：
    python3 scripts/retarget_llm_model.py --env prod                # 只打印将要修改的位置
    python3 scripts/retarget_llm_model.py --env prod --write        # 写到 build/retargeted/prod/
导入 Dify 并发布后，再用 sync-tool 导出，快照会自然更新。

依赖 PyYAML；Dify 导出文件与 yaml.dump(allow_unicode=True) 逐字一致，改写只会影响模型名所在行。
"""

from __future__ import annotations

import argparse
import fnmatch
import sys
from pathlib import Path
from typing import Any, Iterator

import yaml

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PROVIDER = "langgenius/openai_api_compatible/openai_api_compatible"


def iter_model_refs(node: Any, path: str = "") -> Iterator[tuple[str, dict, str]]:
    """遍历出 (路径, 所在字典, 模型名字段) —— LLM 节点用 name，工具模型选择器用 model。"""
    if isinstance(node, dict):
        if "provider" in node:
            model_type = node.get("model_type")
            is_llm = model_type == "llm" or (model_type is None and "mode" in node)
            if is_llm:
                for key in ("name", "model"):
                    if isinstance(node.get(key), str):
                        yield path, node, key
                        break
        for key, value in node.items():
            yield from iter_model_refs(value, f"{path}.{key}" if path else str(key))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from iter_model_refs(value, f"{path}[{index}]")


def node_title(doc: dict, path: str) -> str:
    """把 workflow.graph.nodes[3].data.model 这样的路径翻译成节点标题，便于人工核对。"""
    marker = "workflow.graph.nodes["
    if not path.startswith(marker):
        return path
    index = int(path[len(marker):path.index("]")])
    data = doc["workflow"]["graph"]["nodes"][index].get("data", {})
    return f"{data.get('type')}:{data.get('title')}"


def retarget(doc: dict, provider: str, source: str | None, target: str) -> list[str]:
    changes = []
    for path, holder, key in iter_model_refs(doc):
        if holder.get("provider") != provider:
            continue
        current = holder[key]
        if current == target or (source is not None and current != source):
            continue
        holder[key] = target
        changes.append(f"{node_title(doc, path)}  {current} -> {target}")
    return changes


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", default="prod", help="environments/ 下的环境目录，默认 prod")
    parser.add_argument("--to", default="audit-llm", help="未被 --map 命中的文件使用的别名，默认 audit-llm")
    parser.add_argument("--map", action="append", default=[], metavar="GLOB=ALIAS",
                        help="按文件名通配符指定别名，可重复；先匹配先生效")
    parser.add_argument("--from", dest="source", help="只替换这个模型名；默认替换该供应商下的全部 LLM")
    parser.add_argument("--provider", default=DEFAULT_PROVIDER)
    parser.add_argument("--write", action="store_true", help="写出改写后的 DSL；不加则只打印")
    parser.add_argument("--out-dir", type=Path, help="输出目录，默认 build/retargeted/<env>/")
    args = parser.parse_args(argv)

    source_dir = REPO_ROOT / "environments" / args.env
    files = sorted(source_dir.glob("*.yml"))
    if not files:
        print(f"未找到 DSL：{source_dir}", file=sys.stderr)
        return 1
    out_dir = args.out_dir or REPO_ROOT / "build" / "retargeted" / args.env
    mapping = []
    for item in args.map:
        pattern, sep, alias = item.partition("=")
        if not sep or not pattern or not alias:
            print(f"--map 格式应为 GLOB=ALIAS：{item}", file=sys.stderr)
            return 2
        mapping.append((pattern, alias))

    total = 0
    for file in files:
        doc = yaml.safe_load(file.read_text(encoding="utf-8"))
        target = next((alias for pattern, alias in mapping if fnmatch.fnmatch(file.name, pattern)), args.to)
        changes = retarget(doc, args.provider, args.source, target)
        total += len(changes)
        status = f"{len(changes)} 处" if changes else "无需修改"
        print(f"{file.name}: {status}")
        for change in changes:
            print(f"    {change}")
        if args.write and changes:
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / file.name).write_text(yaml.dump(doc, allow_unicode=True), encoding="utf-8")

    print(f"\n共 {total} 处引用{'已写入 ' + str(out_dir) if args.write and total else '（演练，未写入）' if not args.write else ''}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
