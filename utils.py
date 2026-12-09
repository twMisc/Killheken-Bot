import json
import asyncio
import datetime
import os
import random
import functools
import tempfile

# ========== 常數與檔案路徑 ==========
TAIPEI_TZ = datetime.timezone(datetime.timedelta(hours=8))
COIN_FILE = 'coins.json'
HOLIDAY_FILE = 'holidays.json'
HONGBAO_FILE = 'hongbao.json'
CHECKIN_FILE = 'checkin.json'
STEAL_FILE = 'steal.json'
GAMBLE_STATS_FILE = 'gamble_stats.json'
FIXED_DEPOSIT_FILE = 'fixed_deposit.json'
LOTTO_FILE = 'lotto.json'
LOTTO_AUTO_FILE = 'lotto_auto.json'
HALL_OF_FAME_FILE = 'hall_of_fame.json'
SEASON1_BACKUP_FILE = 'season1_backup.json'
INVENTORY_FILE = 'inventory.json'
BUFFS_FILE = 'active_buffs.json'

# ========== 經濟系統參數 ==========
FIXED_DEPOSIT_INTEREST = 0.05
FIXED_DEPOSIT_RATIO_LIMIT = 0.3

CATCHUP_MULTIPLIER = 1.25
GAMBLE_MAX_BET = 200
SEASON2_RANK_BONUSES = (300, 200, 200)
SEASON2_DEFAULT_BONUS = 100

# 舊版相容常數 (供舊版 Cog 未更新前使用)
ECONOMY_SCALE_BASE = 100
TIER_THRESHOLDS = (0.20, 0.80, 2.00)
TIER_MULTIPLIERS = (3.0, 1.5, 1.0, 0.8)
TIER_LABELS = ('赤貧加成', '勞工加成', '標準', '富豪減成')

LOTTO_MAX_NUM = 50
LOTTO_PRICE = 5
LOTTO_TO_POT = 4
LOTTO_MAX_TICKETS = 3

# ========== 共用非同步鎖 ==========
data_lock = asyncio.Lock()

def with_lock(func):
    """確保檔案 I/O 不會發生資源競用的 Decorator"""
    @functools.wraps(func)
    async def wrapper(*args, **kwargs):
        async with data_lock:
            return await func(*args, **kwargs)
    return wrapper

# ========== 共用輔助函式 ==========
def get_now():
    return datetime.datetime.now(TAIPEI_TZ)

def update_user_coins(user_id, amount=1):
    try:
        with open(COIN_FILE, 'r') as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    
    uid_str = str(user_id)
    new_balance = data.get(uid_str, 0) + amount
    data[uid_str] = new_balance
    
    with open(COIN_FILE, 'w') as f:
        json.dump(data, f)

    return new_balance

def _load_json(path: str, default):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default

def _save_json(path: str, data) -> None:
    dir_path = os.path.dirname(os.path.abspath(path)) or "."
    fd, tmp_path = tempfile.mkstemp(prefix=".tmp_", suffix=".json", dir=dir_path)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if os.path.exists(tmp_path):
            os.unlink(tmp_path)
        raise

def get_median_wealth() -> float:
    data = _load_json(COIN_FILE, {})
    non_zero = sorted(b for b in data.values() if b > 0)
    if not non_zero:
        return 0.0

    n = len(non_zero)
    mid = n // 2
    if n % 2 == 0:
        return (non_zero[mid - 1] + non_zero[mid]) / 2.0
    return float(non_zero[mid])

def get_wealth_tier(user_balance: int, median: float) -> int:
    ratio = user_balance / median if median > 0 else 1.0
    if ratio < TIER_THRESHOLDS[0]:
        return 0
    elif ratio < TIER_THRESHOLDS[1]:
        return 1
    elif ratio <= TIER_THRESHOLDS[2]:
        return 2
    return 3

def get_reward_label(user_balance: int) -> str:
    median = get_median_wealth()
    if median > 0 and user_balance < median:
        return '追趕加成'
    return '標準'

def calc_dynamic_reward(base_amount: int, user_balance: int) -> int:
    median = get_median_wealth()
    mult = CATCHUP_MULTIPLIER if (median > 0 and user_balance < median) else 1.0
    rng = random.uniform(0.8, 1.2)
    return max(1, round(base_amount * mult * rng))

def get_hall_of_fame() -> dict:
    return _load_json(HALL_OF_FAME_FILE, {})

def save_hall_of_fame(data: dict) -> None:
    _save_json(HALL_OF_FAME_FILE, data)

def get_lotto_auto() -> dict:
    return _load_json(LOTTO_AUTO_FILE, {})

def save_lotto_auto(data: dict) -> None:
    _save_json(LOTTO_AUTO_FILE, data)

def get_lotto_data():
    try:
        with open(LOTTO_FILE, 'r') as f:
            data = json.load(f)
            if "pot" not in data: data["pot"] = 0
            if "tickets" not in data: data["tickets"] = {}
            return data
    except (FileNotFoundError, json.JSONDecodeError):
        return {"pot": 0, "tickets": {}}

def save_lotto_data(data):
    _save_json(LOTTO_FILE, data)

def update_gamble_stats(user_id, amount, is_win):
    try:
        with open(GAMBLE_STATS_FILE, 'r') as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
        
    uid_str = str(user_id)
    if uid_str not in data:
        data[uid_str] = {"games_played": 0, "games_won": 0, "net_profit": 0}
        
    data[uid_str]["games_played"] += 1
    if is_win:
        data[uid_str]["games_won"] += 1
    data[uid_str]["net_profit"] += amount
    
    with open(GAMBLE_STATS_FILE, 'w') as f:
        json.dump(data, f)

def get_inventory(user_id):
    try:
        with open(INVENTORY_FILE, 'r') as f:
            data = json.load(f)
            inv = data.get(str(user_id), {})
    except (FileNotFoundError, json.JSONDecodeError):
        inv = {}
    
    # 使用 setdefault 確保 key 存在
    inv.setdefault("passives", {})
    inv.setdefault("consumables", {})
    return inv

def save_inventory(user_id, user_inv):
    try:
        with open(INVENTORY_FILE, 'r') as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    data[str(user_id)] = user_inv
    with open(INVENTORY_FILE, 'w') as f:
        json.dump(data, f)

def get_buffs(user_id):
    try:
        with open(BUFFS_FILE, 'r') as f:
            data = json.load(f)
            return data.get(str(user_id), {})
    except (FileNotFoundError, json.JSONDecodeError):
        return {}

def save_buffs(user_id, user_buffs):
    try:
        with open(BUFFS_FILE, 'r') as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    data[str(user_id)] = user_buffs
    with open(BUFFS_FILE, 'w') as f:
        json.dump(data, f)
