DAILY_REPORT_TEMPLATE = """お疲れ様です。{user_name}です。
本日の日報を提出いたします。
ご確認のほど、よろしくお願いいたします。

■ 作業内容
{work_items}

■進捗
{progress_items}{issues_section}

■次回の作業
{tomorrow}"""


def render_daily_report(
    user_name: str,
    tasks: list[dict[str, str]],
    issues: str,
    tomorrow: str,
) -> str:
    work_items = [
        f"・{task['title'].strip()}"
        for task in tasks
        if task["title"].strip()
    ]
    progress_items = [
        f"・{task['title'].strip() or '業務'}\n　　{task['progress'].strip()}"
        for task in tasks
        if task["progress"].strip()
    ]
    return DAILY_REPORT_TEMPLATE.format(
        user_name=user_name.strip() or "（氏名未設定）",
        work_items="\n".join(work_items) or "（記載なし）",
        progress_items="\n".join(progress_items) or "（記載なし）",
        issues_section=(
            f"\n\n■課題・相談事項\n{issues.strip()}"
            if issues.strip()
            else ""
        ),
        tomorrow=tomorrow.strip() or "（なし）",
    )
