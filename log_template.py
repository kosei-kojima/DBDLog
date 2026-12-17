DAILY_REPORT_TEMPLATE = """{greeting}
本日の日報を提出いたします。
ご確認のほど、よろしくお願いいたします。

{sections}"""


def render_log(user_name: str, tasks: list[dict[str, str]], issues: str, tomorrow: str, feeling: str = "",) -> str:
    work_items = [
        f"・{task['title'].strip()}"
        for task in tasks
        if task["title"].strip()
    ]
    progress_items = [
        f"・{task['title'].strip()}\n　　{task['progress'].strip()}"
        for task in tasks
        if task["title"].strip() and task["progress"].strip()
    ]
    sections = []
    if work_items:
        sections.append("■作業内容\n" + "\n".join(work_items))
    if progress_items:
        sections.append("■進捗\n" + "\n".join(progress_items))
    if issues.strip():
        sections.append(f"■課題・相談事項\n{issues.strip()}")
    if tomorrow.strip():
        sections.append(f"■次回の作業\n{tomorrow.strip()}")
    if feeling.strip():
        sections.append(f"■所感\n{feeling.strip()}")

    clean_user_name = user_name.strip()
    greeting = f"お疲れ様です。{clean_user_name}です。" if clean_user_name else "お疲れ様です。"
    return DAILY_REPORT_TEMPLATE.format(
        greeting=greeting,
        sections="\n\n".join(sections),
    ).rstrip()
