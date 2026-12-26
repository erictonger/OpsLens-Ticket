"""重复诉求聚类：字符/词元 shingle + Jaccard + 并查集。

不依赖中文分词器：英文按单词、中文按字符二元组，对"VPN 无法连接 /
VPN 连不上 / 无法连接 VPN"这类语序变化保持稳定相似度。
"""
from __future__ import annotations

import re

from .models import DuplicateCluster, Ticket

_CJK = r"一-鿿"
_WORD_RE = re.compile(r"[A-Za-z0-9]+")
_CJK_RE = re.compile(f"[{_CJK}]")
_STRIP_RE = re.compile(r"[\s\W_]+", flags=re.UNICODE)


def normalize_text(text: str) -> str:
    return _STRIP_RE.sub("", (text or "").lower())


def shingles(text: str) -> set[str]:
    raw = (text or "").lower()
    tokens = set(_WORD_RE.findall(raw))
    cjk_chars = "".join(_CJK_RE.findall(raw))
    if len(cjk_chars) >= 2:
        for i in range(len(cjk_chars) - 1):
            tokens.add(cjk_chars[i:i + 2])
    elif cjk_chars:
        tokens.add(cjk_chars)
    # 英文/数字词同时补充字符二元组，增强短标题匹配
    compact = normalize_text(raw)
    if len(compact) >= 2:
        for i in range(len(compact) - 1):
            tokens.add(compact[i:i + 2])
    return tokens


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _overlap(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / min(len(a), len(b))


def similarity(a: Ticket, b: Ticket) -> float:
    """重复诉求相似度：以标题（诉求主题）为主。

    采用 Jaccard 与 overlap coefficient 的混合分：前者惩罚长度差异，
    后者让"短标题 vs 长标题"（如 12 字与 16 字）不因长度差被漏判。
    标题缺失时回退到标题+描述全文。
    """
    title_a, title_b = a.subject.strip(), b.subject.strip()
    if title_a and title_b:
        sa, sb = shingles(title_a), shingles(title_b)
    else:
        sa, sb = shingles(f"{a.subject} {a.description}"), \
                 shingles(f"{b.subject} {b.description}")
    return round(0.55 * _jaccard(sa, sb) + 0.45 * _overlap(sa, sb), 4)


class _DSU:
    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def find_clusters(tickets: list[Ticket], config: dict) -> list[DuplicateCluster]:
    min_sim = float(config.get("min_similarity", 0.38))
    recurring_min = float(config.get("recurring_min_similarity", 0.45))
    min_size = int(config.get("min_cluster_size", 2))
    scope = config.get("scope", "same_customer")

    # 只在有标题/描述的单之间比较
    candidates = [t for t in tickets if (t.subject or t.description) and t.ticket_id]
    dsu = _DSU(len(candidates))
    pair_scores: dict[tuple[int, int], float] = {}

    for i in range(len(candidates)):
        for j in range(i + 1, len(candidates)):
            a, b = candidates[i], candidates[j]
            if scope == "same_customer" and a.customer and b.customer \
                    and a.customer != b.customer:
                continue
            score = similarity(a, b)
            if score >= min_sim:
                dsu.union(i, j)
                pair_scores[(i, j)] = score

    groups: dict[int, list[int]] = {}
    for idx in range(len(candidates)):
        groups.setdefault(dsu.find(idx), []).append(idx)

    clusters: list[DuplicateCluster] = []
    cid = 1
    for members_idx in groups.values():
        if len(members_idx) < min_size:
            continue
        members = [candidates[i] for i in members_idx]
        # 组内平均相似度
        scores = [s for (i, j), s in pair_scores.items()
                  if i in members_idx and j in members_idx]
        avg = sum(scores) / len(scores) if scores else 0.0
        months = sorted({m.month_key() for m in members if m.created_at})
        cross_month = len(months) > 1
        high_conf = avg >= recurring_min
        clusters.append(DuplicateCluster(
            cluster_id=f"DUP-{cid:03d}",
            customer=members[0].customer,
            member_ids=[m.ticket_id for m in members],
            subject=members[0].subject or members[0].description[:40],
            similarity=round(avg, 3),
            months=months,
            recurring=cross_month and high_conf,
            cross_month=cross_month,
            confidence="high" if high_conf else "medium",
        ))
        cid += 1

    clusters.sort(key=lambda c: (not c.recurring, not c.cross_month,
                                 -len(c.member_ids), -c.similarity))
    return clusters
