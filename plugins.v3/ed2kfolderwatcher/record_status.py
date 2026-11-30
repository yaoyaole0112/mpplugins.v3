def delivery_status(record, channel, context, store, legacy_delivered):
    if not context.get("enabled"):
        return {"state": "inactive", "text": "未启用"}
    if context.get("error"):
        return {"state": "failed", "text": "目标设置无效"}
    if store is None or store.dirty:
        return {"state": "pending", "text": "投递凭据待确认"}
    entry = store.links.get(store.digest(record), {}).get(channel, {})
    deliveries = dict(record.get(f"{channel}_deliveries") or {})
    deliveries.update(entry.get("deliveries", {}))
    completed = dict(entry.get("targets", {}))
    if record.get(f"{channel}_sent") is True and record.get(f"{channel}_target"):
        completed[record[f"{channel}_target"]] = True
    targets = context["targets"]
    sent = sum(
        deliveries.get(key) is True or context["target_key"] in completed
        or legacy_delivered(destination, thread_id, completed, len(targets), channel)
        for (destination, thread_id), key in targets
    )
    total = len(targets)
    if sent == total and total:
        return {"state": "success", "text": "已投递" if total == 1 else f"已投递 {sent}/{total}"}
    return {"state": "pending", "text": f"部分投递 {sent}/{total}" if sent else "待投递"}


def workflow_summary(record, problem, telegram, ordinary, ordinary_enabled, instant_enabled=False, failure=None):
    uploaded = bool(record.get("upload_mode") or record.get("upload_state") or record.get("upload_kind"))
    verified = record.get("upload_verified") is True
    steps = [{"key": "compute", "label": "计算", "text": "链接无效" if problem else "已完成",
              "state": "failed" if problem else "success"}]
    if uploaded:
        verify_failed = record.get("upload_state") == "failed" and not verified
        steps.append({"key": "verify", "label": "网盘校验",
                      "text": "需重新校验" if problem else "已通过" if verified else "失败" if verify_failed else "待完成",
                      "state": "failed" if problem or verify_failed else "success" if verified else "pending"})
    steps.append({"key": "telegram", "label": "转发链接", **telegram})
    if uploaded:
        upload_kind = record.get("upload_kind")
        orphan_enabled = (
            (upload_kind == "ordinary" and ordinary_enabled)
            or (upload_kind == "instant" and instant_enabled)
        )
        if upload_kind not in {"instant", "ordinary"} and (ordinary_enabled or instant_enabled):
            orphan = {"state": "pending", "text": "缺少类型回执，未执行"}
        elif not orphan_enabled:
            orphan = {"state": "inactive", "text": "秒传跳过" if upload_kind == "instant" else "未启用"}
        else:
            orphan = ordinary
        steps.append({"key": "ordinary", "label": "孤本转存", **orphan})
    try:
        forward_delay = max(0, int(record.get("telegram_forward_delay_seconds", 0)))
    except (TypeError, ValueError):
        forward_delay = 0
    if forward_delay:
        steps.append({"key": "forward_delay", "label": "延迟转发", "text": f"{forward_delay}秒",
                      "state": "pending" if telegram["state"] == "pending" else "success"})
    try:
        orphan_forward_delay = max(0, int(record.get("orphan_telegram_forward_delay_seconds", 0)))
    except (TypeError, ValueError):
        orphan_forward_delay = 0
    if orphan_forward_delay:
        steps.append({"key": "orphan_forward_delay", "label": "孤本延迟转发",
                      "text": f"{orphan_forward_delay}秒",
                      "state": "pending" if ordinary["state"] == "pending" else "success"})
    state, label, detail = "pending", "处理中", ""
    if problem:
        state, label = "failed", "链接无效，需重新计算"
    elif uploaded and not verified:
        if record.get("upload_state") == "failed":
            note = record.get("upload_note", "")
            label = "MP整理失败，等待重新整理" if note.startswith("MP整理失败：") else "上传或网盘校验失败"
            state, detail = "failed", note
        else:
            label = {
                "waiting_mp": "等待MP上传成功回执",
                "upload_queued": "等待上传网盘",
                "queued": "等待上传或校验",
                "uploading": "正在上传网盘",
                "verifying": "等待网盘校验",
            }.get(record.get("upload_state"), "等待上传或网盘校验")
    elif any(step["state"] == "failed" for step in steps):
        state, label = "failed", "转发设置需要修正"
    elif any(step["state"] == "pending" for step in steps):
        label = "等待转发完成"
        if uploaded and (ordinary_enabled or instant_enabled) and record.get("upload_kind") not in {"instant", "ordinary"}:
            label = "缺少上传类型回执，孤本转存未执行"
            detail = "网盘内容校验通过不代表上传类型已确认；缺少可靠回执时不猜测秒传或普通上传类型，也不自动补发孤本转发。"
        if record.get("upload_state") == "failed" and (
            telegram["state"] == "pending"
            or (((record.get("upload_kind") == "ordinary" and ordinary_enabled)
                 or (record.get("upload_kind") == "instant" and instant_enabled))
                and ordinary["state"] == "pending")
        ):
            state, label, detail = "failed", "转发尚未完成，请检查失败原因", record.get("upload_note", "")
    else:
        state = "success"
        label = "已完成" if any(step["key"] in {"telegram", "ordinary"} and step["state"] == "success"
                               for step in steps) else "计算与校验已完成" if uploaded else "计算已完成"
    if state != "success" and not problem and failure and failure.get("exhausted"):
        state, label, detail = "failed", "未完成，已停止自动重试", failure.get("error", "")
    return {"state": state, "label": label, "steps": steps, "detail": detail}
