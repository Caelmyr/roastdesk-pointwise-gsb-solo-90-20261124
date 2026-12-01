"""Blind cut orders: sealed stratified draws and design-based estimators.

Sampling design (sealed before any cut):
  * Four retained whole beans are split into two strata by surface band:
    a light stratum and a non-light stratum, with exactly two beans each.
  * One bean is drawn from each stratum using the operating-system CSPRNG
    (``secrets``), independently and with equal probability.
  * Consequences, provable from the design:
      - every one of the four beans has marginal inclusion probability 1/2,
        so no bean is denied a chance before the draw;
      - every realized pair contains one light and one non-light bean, giving
        the floor inspector the requested side-by-side contrast on every order;
      - the sample mean of the two cut cores is the Horvitz-Thompson estimator
        of the four-bean burnt-core proportion, unbiased for every truth;
      - a double-burnt bag can only be estimated when both of its beans can be
        selected together. Mixed bags have positive joint inclusion (1/4);
        single-color bags have joint inclusion zero under this design, so when
        such a bag exists the double-burnt bag total is not estimable for all
        truths and the order says so instead of producing a number.
"""

from hashlib import sha256
from itertools import combinations
import json
import secrets

from image_lab.validation import Invalid

from .store import stamp

LIGHT = "light"
NON_LIGHT = "non_light"
DRAW_NAME = "stratified_one_from_each_surface_stratum"


def surface_group(band):
    """Surface groups used by the design; only light vs non-light matters."""
    return LIGHT if band == LIGHT else NON_LIGHT


def retained_beans(report):
    """Return the four retained beans in the archived table's top-to-bottom order."""
    beans = [row for row in report["rows"] if not row["excluded"]]
    if len(beans) != 4:
        raise Invalid("盲切单要求已存抽检中恰好保留四颗豆。")
    if any(bean["touches_crop"] for bean in beans):
        raise Invalid("碰裁框的豆不能用，请先在抽检中排除并重新保存。")
    groups = {LIGHT: [], NON_LIGHT: []}
    for index, bean in enumerate(beans):
        groups[surface_group(bean["band"])].append((index, bean["id"]))
    if len(groups[LIGHT]) != 2 or len(groups[NON_LIGHT]) != 2:
        raise Invalid("保留的四颗必须是两颗表面偏浅、两颗表面不偏浅。")
    return beans, groups


def bags(beans):
    """Cabinet bags follow the original table order: first two and last two."""
    return [
        {"bag": 1, "positions": [0, 1], "beans": [beans[0]["id"], beans[1]["id"]],
         "groups": [surface_group(beans[0]["band"]), surface_group(beans[1]["band"])]},
        {"bag": 2, "positions": [2, 3], "beans": [beans[2]["id"], beans[3]["id"]],
         "groups": [surface_group(beans[2]["band"]), surface_group(beans[3]["band"])]},
    ]


def pair_probabilities(beans):
    """Probability of each of the six unordered two-bean pairs under the design."""
    ids = [bean["id"] for bean in beans]
    probs = {}
    for left, right in combinations(ids, 2):
        bean_a = next(bean for bean in beans if bean["id"] == left)
        bean_b = next(bean for bean in beans if bean["id"] == right)
        cross = surface_group(bean_a["band"]) != surface_group(bean_b["band"])
        probs[f"{left}|{right}"] = 0.25 if cross else 0.0
    return probs


def draw(groups):
    """True-random stratified draw: one bean from each stratum, CSPRNG, equal chance."""
    light_pick = secrets.choice(groups[LIGHT])
    non_light_pick = secrets.choice(groups[NON_LIGHT])
    chosen = sorted([light_pick, non_light_pick])
    return [
        {"position": chosen[0][0], "bean_id": chosen[0][1]},
        {"position": chosen[1][0], "bean_id": chosen[1][1]},
    ]


def canonical(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def seal_hash(envelope):
    """Commitment hash over every pre-cut fact, including the drawn positions."""
    return sha256(canonical(envelope)).hexdigest()


def build_order(report):
    """Assemble and seal an order; the drawn ids exist only inside the sealed record."""
    beans, groups = retained_beans(report)
    cabinet = bags(beans)
    chosen = draw(groups)
    envelope = {
        "design": DRAW_NAME,
        "rng": "secrets.SystemRandom（操作系统级 CSPRNG 真随机源）",
        "rules": [
            "偏浅层与不偏浅层各放两颗豆。",
            "每层用操作系统 CSPRNG 独立等概率抽一颗，层内每颗概率 1/2。",
            "两层抽取相互独立，因此每个跨表面（一浅一不浅）组合的概率为 1/4。",
            "同表面组合的概率为 0，永远不会被抽中。",
            "每颗豆的边际入样概率都是 1/2，没有一颗在抽之前就没有机会。",
        ],
        "beans": [
            {"position": index, "bean_id": bean["id"], "band": bean["band"],
             "lightness": bean["lightness"], "surface": surface_group(bean["band"])}
            for index, bean in enumerate(beans)
        ],
        "bags": cabinet,
        "pair_probabilities": pair_probabilities(beans),
        "drawn_positions": [chosen[0]["position"], chosen[1]["position"]],
        "drawn_bean_ids": [chosen[0]["bean_id"], chosen[1]["bean_id"]],
    }
    mixed_bags = [item["bag"] for item in cabinet if len(set(item["groups"])) == 2]
    mono_bags = [item["bag"] for item in cabinet if len(set(item["groups"])) == 1]
    return {
        "envelope": envelope,
        "seal": seal_hash(envelope),
        "estimable_double_burnt": not mono_bags,
        "mixed_bags": mixed_bags,
        "blocked_bags": mono_bags,
    }


def public_view(order):
    """Pre-reveal view: method, probabilities and seal, but no drawn positions."""
    envelope = order["envelope"]
    return {
        "id": order["id"],
        "report_id": order["report_id"],
        "sample_id": order["sample_id"],
        "created": order["created"],
        "status": order["status"],
        "design": envelope["design"],
        "rng": envelope["rng"],
        "rules": envelope["rules"],
        "beans": envelope["beans"],
        "bags": envelope["bags"],
        "pair_probabilities": envelope["pair_probabilities"],
        "seal": order["seal"],
        "revealed": order["revealed"] is not None,
        "estimable_double_burnt": order["estimable_double_burnt"],
        "mixed_bags": order["mixed_bags"],
        "blocked_bags": order["blocked_bags"],
        "observations": order["observations"],
        "estimates": order.get("estimates"),
    }


def full_view(order):
    view = public_view(order)
    view["envelope"] = order["envelope"]
    view["revealed_at"] = order["revealed"]
    view["completed_at"] = order.get("completed_at")
    return view


def record_observation(order, bean_id, burnt_core):
    """Append one actual cut result. Surface color is never accepted as a proxy."""
    drawn = order["envelope"]["drawn_bean_ids"]
    if bean_id not in drawn:
        raise Invalid("只能登记本单抽中两颗豆的切面结果。")
    if order["status"] == "complete":
        raise Invalid("两个切面结果均已登记，本单已封账。")
    for entry in order["observations"]:
        if entry["bean_id"] == bean_id:
            raise Invalid("这颗豆的切面结果已经登记过。")
    order["observations"].append({"bean_id": bean_id, "burnt_core": bool(burnt_core)})
    if len(order["observations"]) == 2:
        order["status"] = "complete"
        order["completed_at"] = stamp()
        order["estimates"] = estimate(order)
    return order


def estimate(order):
    """Design-based estimates; only produced once both actual cut faces exist."""
    by_id = {entry["bean_id"]: entry["burnt_core"] for entry in order["observations"]}
    drawn = order["envelope"]["drawn_bean_ids"]
    if any(bean_id not in by_id for bean_id in drawn):
        return None
    burnt = sum(1 for bean_id in drawn if by_id[bean_id])
    proportion = burnt / 2
    result = {
        "burnt_core_proportion": {
            "estimator": "两颗切面的样本均值（Horvitz-Thompson，每颗入样概率 1/2）",
            "value": proportion,
            "burnt_cores_seen": burnt,
            "cut": 2,
            "unbiased_for_every_truth": True,
        }
    }
    if order["estimable_double_burnt"]:
        # Each mixed bag: both beans selected together with joint probability 1/4.
        bag_terms = []
        total = 0.0
        for item in order["envelope"]["bags"]:
            pair_ids = item["beans"]
            if all(bean_id in by_id for bean_id in pair_ids):
                term = 4 if all(by_id[bean_id] for bean_id in pair_ids) else 0
            else:
                term = 0
            bag_terms.append({"bag": item["bag"], "term": term,
                              "both_beans_cut": all(bean_id in by_id for bean_id in pair_ids)})
            total += term
        result["double_burnt_bags"] = {
            "estimator": "逐袋求和：4 × 指示（该袋两颗都被切到且都有焦芯），成对入样联合概率 1/4",
            "value": total,
            "bag_terms": bag_terms,
            "unbiased_for_every_truth": True,
            "note": "该估计在抽法意义下无偏，但取值只能是 0 或 4，方差较大，重复开单后平均才还原真实双焦袋数。",
        }
    else:
        result["double_burnt_bags"] = {
            "estimable": False,
            "blocked_bags": order["blocked_bags"],
            "reason": ("同表面袋里的两颗在分层抽法下永远不会同时入样（联合入样概率 0），"
                       "因此不存在对所有真实焦芯情况都无偏的双焦袋数估计量。"),
        }
    return result
