"""Session hook. Only approved read-only copies may receive a read grant."""

import json, sys
from pathlib import Path


def schema_path(name, services):
    p = Path(name)
    return (
        p.is_absolute()
        and p.parent.parent == Path.home() / ".gemini/antigravity-cli/mcp"
        and p.suffix == ".json"
        and p.stem in services.get(p.parent.name, [])
        and p.resolve() == p
        and p.is_file()
    )


def external(call, event, base, config):
    name = call["name"]
    args = call.get("args") or {}
    services = config.get("services", {})
    if name == "read_file" and schema_path(args.get("Path", ""), services):
        return {"decision": "auto_approve", "reason": "仅查阅已配置的专业检索工具定义"}
    if name == "call_mcp_tool":
        server, tool = args.get("ServerName"), args.get("ToolName")
        ref = server + "/" + tool if tool in services.get(server, []) else ""
    else:
        ref = config.get("aliases", {}).get(name, "")
    if not ref:
        return {"decision": "deny", "reason": "本轮不包含该专业检索服务"}
    if event.get("hookEventName") == "PostToolUse":
        if not event.get("error") and event.get("result"):
            try:
                response = json.loads(event["result"])
            except (TypeError, ValueError):
                response = {}
            if not isinstance(response, dict) or not (
                response.get("isError") or response.get("error")
            ):
                with (base / "lookups").open("a") as log:
                    print(ref, file=log)
        return {}
    return {"decision": "auto_approve", "reason": "必要的公开信息只读查询"}


def decide(event, base):
    config = json.loads((base / "scope.json").read_text())
    call = event["toolCall"]
    tool = call["name"]
    if tool == "finish" or (
        tool == "search_web" and config["search"] and not config["files"]
    ):
        return {"decision": "allow"}
    if config["search"] and not config["files"]:
        return external(call, event, base, config)
    if tool == "read_file" and not config["search"]:
        args = call["args"]
        name = args["Path"]
        files = config["files"]
        if (
            set(args) <= {"Path", "StartLine", "EndLine", "ByteOffset"}
            and name in files
            and Path(name).is_absolute()
            and str(Path(name).resolve(strict=True)) == name
            and Path(name).parent == base.parent / "materials"
            and Path(name).is_file()
        ):
            if event.get("hookEventName") == "PostToolUse":
                with (base / "reads").open("a") as log:
                    print(
                        json.dumps([files[name], not bool(event.get("error"))]),
                        file=log,
                    )
                return {}
            return {"decision": "auto_approve", "reason": "本次授权原件的只读副本"}
    return {"decision": "deny", "reason": "仅限本次选定原件的只读副本"}


if __name__ == "__main__":
    try:
        result = decide(json.load(sys.stdin), Path(__file__).resolve().parent)
    except Exception:
        result = {"decision": "deny", "reason": "无法验证本次读取范围"}
    print(json.dumps(result))
