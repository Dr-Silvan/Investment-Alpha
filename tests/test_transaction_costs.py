import json
import tempfile
import threading
import unittest
import urllib.request
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import server

CFG = {
    "commissionRatePct": Decimal("0.07"), "commissionRounding": "FLOOR",
    "transactionTaxRatePct": Decimal("0.00205"), "transactionTaxRounding": "CEILING",
}


class CostModelTests(unittest.TestCase):
    def test_broker_statements_are_reproduced(self):
        cases = [  # quantity, sell price, commission, tax (None = not confirmed by the broker statement)
            (689, 53.6065, "25.85", None),
            (65, 304.17, "13.83", "0.41"),
            (24, 165.395, "2.77", "0.09"),
            (25, 143.91, "2.51", "0.08"),
            (48, 44.76, "1.50", "0.05"),
            (220, 87.1002, "13.41", "0.40"),
        ]
        for quantity, price, commission, tax in cases:
            with self.subTest(quantity=quantity, price=price):
                costs = server.sell_costs(quantity, price, CFG)
                self.assertEqual(costs["commission"], Decimal(commission))
                if tax is not None:
                    self.assertEqual(costs["transactionTax"], Decimal(tax))

    def test_axp_full_position(self):
        quantity = 65
        average = (20 * 300.11 + 45 * 303.59) / 65  # 302.519230769...
        costs = server.close_costs(quantity, 304.17, CFG)
        columns = server.result_columns(costs, Decimal(quantity) * server.dec(average), Decimal(quantity) * (Decimal("304.17") - server.dec(average)))
        self.assertAlmostEqual(columns["buy_value"], 19663.75, places=6)
        self.assertEqual(float(costs["sell_value"]), 19771.05)
        self.assertEqual(columns["gross_profit"], 107.30)
        self.assertEqual(columns["total_cost"], 14.24)
        self.assertEqual(columns["net_profit"], 93.06)
        self.assertEqual(round(columns["gross_return"], 4), 0.5457)
        self.assertEqual(round(columns["net_return"], 4), 0.4733)

    def test_flat_trade_loses_the_costs(self):
        costs = server.close_costs(48, 44.76, CFG)
        columns = server.result_columns(costs, Decimal(48) * Decimal("44.76"), Decimal(0))
        self.assertEqual(columns["gross_profit"], 0.0)
        self.assertEqual(columns["net_profit"], -1.55)
        self.assertEqual(round(columns["net_return"], 4), -0.0721)

    def test_manual_zero_differs_from_empty(self):
        auto = server.close_costs(65, 304.17, CFG, None, "")
        manual = server.close_costs(65, 304.17, CFG, 0, 0)
        self.assertEqual((auto["commission_mode"], auto["transaction_tax_mode"]), ("auto", "auto"))
        self.assertEqual(auto["total_cost"], Decimal("14.24"))
        self.assertEqual((manual["commission_mode"], manual["transaction_tax_mode"]), ("manual", "manual"))
        self.assertEqual(manual["total_cost"], Decimal("0.00"))
        self.assertEqual(manual["estimated_commission"], Decimal("13.83"))
        with self.assertRaises(ValueError):
            server.close_costs(65, 304.17, CFG, -1, None)

    def test_zero_quantity_or_price_costs_nothing(self):
        self.assertEqual(server.sell_costs(0, 10, CFG)["commission"], Decimal("0.00"))
        self.assertEqual(server.sell_costs(10, 0, CFG)["transactionTax"], Decimal("0.00"))

    def test_rounding_boundaries(self):
        # 0.07% of $100.00 is exactly $0.07; of $100.01 it is 0.070007 -> floor 0.07
        self.assertEqual(server.sell_costs(1, "100.00", CFG)["commission"], Decimal("0.07"))
        self.assertEqual(server.sell_costs(1, "100.01", CFG)["commission"], Decimal("0.07"))
        # any positive tax rounds up to at least a cent
        self.assertEqual(server.sell_costs(1, "1.00", CFG)["transactionTax"], Decimal("0.01"))

    def test_break_even_covers_costs(self):
        price = server.break_even_price(65, (20 * 300.11 + 45 * 303.59) / 65, CFG)
        avg = server.dec((20 * 300.11 + 45 * 303.59) / 65)
        def net(p):
            c = server.sell_costs(65, p, CFG)
            return Decimal(65) * (server.dec(p) - avg) - c["commission"] - c["transactionTax"]
        self.assertGreaterEqual(net(price), 0)
        self.assertLess(net(round(price - 0.01, 2)), 0)
        self.assertGreater(price, float(avg))

    def test_net_reward_risk(self):
        rr = server.net_reward_risk(100, 50, 45, 60, CFG)
        self.assertAlmostEqual(rr["grossRR"], 2.0)
        self.assertLess(rr["netRR"], rr["grossRR"])


class CostLedgerTests(unittest.TestCase):
    def run_server(self, tmp):
        httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{httpd.server_port}"

        def request(path, method="GET", payload=None):
            req = urllib.request.Request(base + path, method=method, data=None if payload is None else json.dumps(payload).encode(),
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=5) as response:
                return json.load(response)
        return httpd, thread, request

    def test_close_partial_sell_and_settings_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(server, "DB_PATH", Path(tmp) / "t.db"), patch.object(server, "DATA", Path(tmp)), \
                    patch.object(server, "latest_market_close", return_value={"price": 304.17, "asOf": "2026-12-18"}):
                server.init_db()
                with server.connect() as db:
                    db.execute("INSERT INTO account_snapshots(value,note,recorded_at) VALUES(40000,'i','2026-01-01')")
                httpd, thread, request = self.run_server(tmp)
                try:
                    pos = request("/api/positions", "POST", {"ticker": "AXP", "averagePrice": (20 * 300.11 + 45 * 303.59) / 65, "quantity": 65})
                    preview = request("/api/costs/preview", "POST", {"positionId": pos["id"], "price": 304.17})
                    self.assertEqual(preview["netProfit"], 93.06)
                    closed = request(f"/api/positions/{pos['id']}", "PATCH", {"status": "closed", "exitPrice": 304.17, "closedAt": "2026-12-18"})
                    self.assertEqual(closed["net_profit"], 93.06)
                    self.assertEqual(closed["commission_mode"], "auto")
                    self.assertEqual(round(closed["result_pct"], 4), 0.4733)
                    with server.connect() as db:
                        self.assertEqual(server.build_equity_timeline(db)[-1]["value"], 40093.06)
                    # A rate change must not rewrite the closed record.
                    request("/api/settings", "POST", {"commissionRatePct": 0.5})
                    with server.connect() as db:
                        server.migrate_transaction_costs(db)
                        row = db.execute("SELECT net_profit, applied_commission_rate FROM positions WHERE id=?", (pos["id"],)).fetchone()
                    self.assertEqual((row["net_profit"], row["applied_commission_rate"]), (93.06, 0.07))
                    request("/api/settings", "POST", {"commissionRatePct": 0.07})
                    # Manual costs win, and a partial sell with an empty fee gets the estimate once.
                    pos2 = request("/api/positions", "POST", {"ticker": "XLU", "averagePrice": 44.76, "quantity": 96})
                    request(f"/api/positions/{pos2['id']}/actions", "POST", {"actionType": "sell", "price": 44.76, "quantity": 48, "fee": None, "primaryReason": "x"})
                    closed2 = request(f"/api/positions/{pos2['id']}", "PATCH", {"status": "closed", "exitPrice": 44.76, "commission": 1.5, "transactionTax": 0})
                    self.assertEqual(closed2["commission_mode"], "manual")
                    self.assertEqual(closed2["total_cost"], 1.55 + 1.5)
                    self.assertEqual(closed2["net_profit"], -3.05)
                    # History edit: fixing the sell price recomputes net P&L.
                    edited = request(f"/api/positions/{pos['id']}", "PATCH", {"historyEdit": True, "exitPrice": 305.0, "commission": None, "transactionTax": None})
                    expected = server.close_costs(65, 305.0, CFG)
                    self.assertEqual(edited["total_cost"], float(expected["total_cost"]))
                finally:
                    httpd.shutdown(); httpd.server_close(); thread.join(timeout=3)

    def test_migration_marks_old_records_estimated(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(server, "DB_PATH", Path(tmp) / "t.db"), patch.object(server, "DATA", Path(tmp)):
                server.init_db()
                with server.connect() as db:
                    db.execute("DELETE FROM settings WHERE key='cost_migration_version'")
                    db.execute("INSERT INTO account_snapshots(value,note,recorded_at) VALUES(10000,'i','2026-01-01')")
                    db.execute("""INSERT INTO positions(ticker,average_price,quantity,current_price,opened_at,created_at,status,closed_at,exit_price,result_pct,realized_pnl)
                        VALUES('APH',80,220,87.1002,'2026-11-01','x','closed','2026-12-01',87.1002,8.8,0)""")
                    pid = db.execute("SELECT id FROM positions").fetchone()[0]
                    gross = 220 * (87.1002 - 80)
                    db.execute("INSERT INTO realized_events(source_kind,source_id,amount,note,recorded_at) VALUES('position',?,?,'p','2026-12-01')", (pid, gross))
                    server.migrate_transaction_costs(db)
                    row = db.execute("SELECT * FROM positions WHERE id=?", (pid,)).fetchone()
                    amount = db.execute("SELECT amount FROM realized_events").fetchone()[0]
                    self.assertEqual(row["commission_mode"], "auto")
                    self.assertIsNone(row["actual_commission"])
                    self.assertEqual(row["total_cost"], 13.81)
                    self.assertAlmostEqual(amount, round(gross - 13.81, 2), places=2)
                    # Running again changes nothing (no double deduction).
                    server.migrate_transaction_costs(db)
                    self.assertEqual(db.execute("SELECT amount FROM realized_events").fetchone()[0], amount)


if __name__ == "__main__":
    unittest.main()
