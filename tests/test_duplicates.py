"""重复诉求聚类：跨月复发识别与负样本不误报。"""
from pathlib import Path

from opslens_ticket.config import load_contracts
from opslens_ticket.duplicates import find_clusters
from opslens_ticket.loader import load_inputs

DEMO = Path(__file__).resolve().parents[1] / "demo"


def _demo_tickets():
    contracts = load_contracts()
    return load_inputs([str(DEMO / "tickets-*.csv")], contracts).tickets


def test_cross_month_vpn_cluster():
    clusters = find_clusters(_demo_tickets(), load_contracts()["duplicates"])
    vpn = next(c for c in clusters if set(c.member_ids) >= {"T-1009", "T-1102"})
    assert set(vpn.member_ids) == {"T-1009", "T-1010", "T-1102"}
    assert vpn.recurring is True
    assert vpn.cross_month is True
    assert vpn.confidence == "high"


def test_low_confidence_cross_month_not_recurring():
    clusters = find_clusters(_demo_tickets(), load_contracts()["duplicates"])
    pw = next(c for c in clusters if "T-1007" in c.member_ids)
    assert pw.cross_month is True
    assert pw.recurring is False
    assert pw.confidence == "medium"


def test_same_month_cluster_detected():
    clusters = find_clusters(_demo_tickets(), load_contracts()["duplicates"])
    mail = next(c for c in clusters if "T-1108" in c.member_ids)
    assert set(mail.member_ids) == {"T-1108", "T-1109"}
    assert mail.recurring is False


def test_different_customers_not_grouped():
    from opslens_ticket.models import Ticket
    ts = [
        Ticket(ticket_id="A1", customer="甲", subject="VPN 无法连接", source_file="x", source_row=2),
        Ticket(ticket_id="B1", customer="乙", subject="VPN 无法连接", source_file="x", source_row=3),
    ]
    clusters = find_clusters(ts, load_contracts()["duplicates"])
    assert clusters == []
