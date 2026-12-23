from datetime import datetime
import re

from modules.utils import sleep, logging, istr, CN, EN
from .InCafe import InCafe


def touch_times(times, today):
    """按本机日期解析全部时间，避免执行到一半才发现输入有误。"""
    targets = set()
    for item in times.replace("，", ",").split(","):
        item = item.strip()
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", item):
            raise ValueError(f"Invalid cafe time {item!r}, expected HH:MM")
        hour, minute = map(int, item.split(":"))
        targets.add(today.replace(hour=hour, minute=minute, second=0, microsecond=0))
    return sorted(targets)


def run_timed_touch(times):
    """动作流只运行一次，不跨天等待，也不补跑已错过的时段。"""
    for target in touch_times(times, datetime.now()):
        logging.info(istr({CN: f"咖啡馆摸头时间 {target:%H:%M}", EN: f"Cafe visit at {target:%H:%M}"}))
        now = datetime.now()
        while now < target:
            sleep(min(30, (target - now).total_seconds()))
            now = datetime.now()
        if now.replace(second=0, microsecond=0) != target:
            logging.info(istr({CN: "已过该时段，跳过", EN: "Skipping missed cafe visit"}))
            continue
        visit = InCafe(touch_only=True)
        visit.run()
        if visit.status != visit.STATUS_SUCCESS:
            raise RuntimeError(f"Cafe visit failed at {target:%H:%M}")
    return True
