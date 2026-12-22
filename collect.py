"""在 GitHub 的雲端主機上，每 10 分鐘記錄一次台北市 YouBike 全站點狀況。

為什麼用「一個工作連跑 5 小時多」，而不是叫 GitHub 每 10 分鐘啟動一次：
GitHub 的定時啟動常常延遲、甚至略過；開著一個工作自己看時鐘，時間才會準。

用法：python collect.py          持續收集
      python collect.py --once   只抓一次（測試用）
輸出：data/YYYYMMDD/HHMM.csv.gz（檔名是台北時間的預定時刻）
"""
import csv
import gzip
import io
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

URL = "https://tcgbusfs.blob.core.windows.net/dotapp/youbike/v2/youbike_immediate.json"
ROOT = Path(__file__).resolve().parent
# 雲端主機用的是世界標準時間，一定要明確指定台北時間
TAIPEI = timezone(timedelta(hours=8))
# 欄位和筆電版相同，之後兩邊資料才能直接合併
COLS = ["抓取時間", "stop_id", "站名", "行政區", "營運中", "車柱數", "可借車", "可還空位", "站點更新時間"]
STEP = timedelta(minutes=10)
END = datetime(2027, 1, 12, 23, 55, tzinfo=TAIPEI)  # 12/23 起算剛好完整 3 週
# GitHub 單一工作上限 6 小時，提早收工才不會被強制中斷
MAX_RUN = timedelta(hours=5, minutes=20)


def now():
    return datetime.now(TAIPEI)


def fetch():
    """抓一次資料；網路偶爾會斷，所以最多試 3 次，每次隔 20 秒。"""
    for attempt in range(3):
        try:
            with urllib.request.urlopen(URL, timeout=40) as r:
                return json.load(r)
        except Exception:
            if attempt == 2:
                raise
            time.sleep(20)


def collect(slot):
    """每次存成獨立小檔：若一直改同一個大檔，git 每次都會留一份完整副本，repo 會暴增。"""
    path = ROOT / "data" / f"{slot:%Y%m%d}" / f"{slot:%H%M}.csv.gz"
    if path.exists():  # 前後兩個工作交接時可能碰到同一時刻，不重複收
        return
    t = now()
    rows = [[t.strftime("%Y-%m-%d %H:%M:%S"), s["sno"], s["sna"].replace("YouBike2.0_", ""),
             s["sarea"], s["act"], s["Quantity"], s["available_rent_bikes"],
             s["available_return_bikes"], s["mday"]] for s in fetch()]
    if not rows:
        raise ValueError("來源回傳 0 站")
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(COLS)
    w.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(gzip.compress(buf.getvalue().encode("utf-8-sig")))
    print(f"{t:%Y-%m-%d %H:%M:%S} 成功 {len(rows)} 站", flush=True)


def git(*args):
    subprocess.run(["git", *args], cwd=ROOT, check=True, timeout=120)


def save(slot):
    """每次收完就上傳，工作中途斷掉也只會少一筆。"""
    git("add", "data")
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT).returncode:
        git("commit", "-q", "-m", f"資料 {slot:%Y-%m-%d %H:%M}")
    # 先接上遠端可能的新修改再推，避免有人改 README 就推不上去
    git("pull", "-q", "--rebase")
    git("push", "-q")


def floor_slot(t):
    return t.replace(minute=t.minute // 10 * 10, second=0, microsecond=0)


def main():
    if "--once" in sys.argv:
        slot = floor_slot(now())
        collect(slot)
        save(slot)
        return
    started = now()
    while True:
        slot = floor_slot(now()) + STEP
        if slot > END or slot - started > MAX_RUN:
            return
        time.sleep(max(0, (slot - now()).total_seconds()))
        # 單次失敗只記錄、不中止，否則一次斷線會害後面幾小時全漏；
        # 上傳失敗的資料已在本機 commit，下一輪會一起推上去
        for name, step in (("抓取", collect), ("上傳", save)):
            try:
                step(slot)
            except Exception as e:
                print(f"{now():%Y-%m-%d %H:%M:%S} {name}失敗 {e!r}", flush=True)


if __name__ == "__main__":
    main()
