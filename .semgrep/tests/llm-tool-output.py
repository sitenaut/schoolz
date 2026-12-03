from services.tool_output import object_list, recover_spilled_input


def subscripts_the_input(response):
    tool_use = next((b for b in response.content if b.type == "tool_use"), None)
    # ruleid: llm-tool-input-subscripted
    for row in tool_use.input["items"]:
        print(row)
    # ruleid: llm-tool-input-subscripted
    title = tool_use.input["title"]
    # ok: llm-tool-input-subscripted
    rows = tool_use.input.get("items") or []
    # ok: llm-tool-input-subscripted
    data = recover_spilled_input(tool_use.input)
    return title, rows, data


def reads_items(tool_use, record_parse_issue):
    items, dropped = object_list(recover_spilled_input(tool_use.input).get("items"))
    out = []
    for item in items:
        # ruleid: llm-tool-item-subscripted-unchecked
        out.append(item["title"])
    for item in items:
        if not item.get("title") or not item.get("category"):
            record_parse_issue("x.scan", "unexpected_format")
            continue
        # ok: llm-tool-item-subscripted-unchecked
        title = item["title"][:300]
        # ok: llm-tool-item-subscripted-unchecked
        category = item["category"]
        # ruleid: llm-tool-item-subscripted-unchecked
        start = item["start_date"]
        # ok: llm-tool-item-subscripted-unchecked
        item["category"] = category.lower()
        out.append((title, start))
    for i, item in enumerate(items):
        # ok: llm-tool-item-subscripted-unchecked
        if item.get("link_url"):
            out.append(item["link_url"])
        # ok: llm-tool-item-subscripted-unchecked
        if isinstance(item.get("summary"), str) and item["summary"].strip():
            out.append(i)
        # ruleid: llm-tool-item-subscripted-unchecked
        out.append(item["person_name"])
    return out


def reads_conditional_items(tool_use):
    raw, dropped = object_list(tool_use.input.get("items")) if tool_use else ([], [])
    for entry in raw:
        # ruleid: llm-tool-item-subscripted-unchecked
        yield entry["date"]
        # ok: llm-tool-item-subscripted-unchecked
        yield entry.get("date")


def not_tool_output(rows):
    for row in rows:
        # ok: llm-tool-item-subscripted-unchecked
        yield row["id"]
