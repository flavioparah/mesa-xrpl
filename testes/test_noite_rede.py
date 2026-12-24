"""Mesa da Noite na testnet, contra um ledger de mentira que decodifica e confere cada transação assinada."""
import hashlib
import json
import re
from decimal import Decimal as De

import pytest
from xrpl.asyncio.clients.utils import json_to_response
from xrpl.clients import JsonRpcClient
from xrpl.core.binarycodec import decode, encode_for_signing
from xrpl.core.keypairs import is_valid_message
from xrpl.models import XRP  # noqa: F401
from xrpl.wallet import Wallet

from mesa import noite as N, noite_rede as R


class Ledger(JsonRpcClient):
    def __init__(self, rede=1):
        super().__init__("http://falso"); self.rede, self.seq = rede, 100; self.contas, self.tok, self.of, self.txs, self.linhas = {}, {}, {}, {}, set()
        self.cai_depois = None; self.fora = False; self.recusa = 0

    async def _request_impl(self, req, **k):
        if self.fora: raise ConnectionError("rede fora")
        d = req.to_dict(); m = d["method"]; self.seq += 1; ok = lambda **x: json_to_response(dict(result=dict(status="success", **x)))
        er = lambda e: json_to_response(dict(result=dict(status="error", error=e)))
        if m == "server_info":
            return ok(info=dict(network_id=self.rede, build_version="2.5.0", validated_ledger=dict(seq=self.seq, base_fee_xrp=.00001, reserve_base_xrp=1, reserve_inc_xrp=.2), load_factor=1))
        if m == "account_info":
            a = self.contas.get(d["account"]); return ok(account_data=dict(Balance=str(int(a["xrp"] * 10**6)), Sequence=a["seq"]), validated=True) if a else er("actNotFound")
        if m == "account_lines":
            return ok(account=d["account"], lines=[dict(account=i, currency=c, balance=str(v)) for (dono, c, i), v in self.tok.items() if dono == d["account"]])
        if m == "fee": return ok(drops=dict(base_fee="10", minimum_fee="10", open_ledger_fee="10", median_fee="5000"), current_ledger_size="1", expected_ledger_size="1000", max_queue_size="2000", current_queue_size="0", ledger_current_index=self.seq, levels={})
        if m == "ledger": return ok(ledger_index=self.seq, ledger=dict(ledger_index=str(self.seq)), validated=True)
        if m == "tx":
            t = self.txs.get(d["transaction"]); return ok(validated=True, hash=d["transaction"], tx_json=t[0], meta=dict(TransactionResult=t[1])) if t else er("txnNotFound")
        if m == "submit":
            t = decode(d["tx_blob"]); assert is_valid_message(bytes.fromhex(encode_for_signing({k: v for k, v in t.items() if k != "TxnSignature"})), bytes.fromhex(t["TxnSignature"]), t["SigningPubKey"])
            h = hashlib.sha512(bytes.fromhex("54584E00" + d["tx_blob"])).hexdigest()[:64].upper()
            if h not in self.txs:
                c = self.contas[t["Account"]]; assert t["Sequence"] == c["seq"] and t["LastLedgerSequence"] > self.seq
                c["seq"] += 1; c["xrp"] -= De(t["Fee"]) / 10**6; self.txs[h] = (t, self.aplicar(t))
            if self.cai_depois == t["TransactionType"]: self.cai_depois = None; self.fora = True; raise ConnectionError("caiu depois do envio")
            return ok(engine_result=self.txs[h][1], engine_result_message="", tx_json=t, accepted=True)
        raise AssertionError(m)

    def mover(self, de, para, a, fator=De(1)):
        if isinstance(a, str):
            v = De(a) / 10**6 * fator; self.contas[de]["xrp"] -= v; self.contas[para]["xrp"] += v; assert self.contas[de]["xrp"] >= 1, "sem XRP"
            return
        v, c, i = De(a["value"]) * fator, a["currency"], a["issuer"]
        if de != i: self.tok[de, c, i] -= v; assert self.tok[de, c, i] >= 0
        if para != i: assert (para, c, i) in self.linhas, "sem linha de confiança"; self.tok[para, c, i] = self.tok.get((para, c, i), De(0)) + v

    def aplicar(self, t):
        k, eu = t["TransactionType"], t["Account"]; val = lambda a: De(a) / 10**6 if isinstance(a, str) else De(a["value"]); tipo = lambda a: "XRP" if isinstance(a, str) else (a["currency"], a["issuer"])
        if k == "TrustSet": a = t["LimitAmount"]; self.linhas.add((eu, a["currency"], a["issuer"])); self.tok.setdefault((eu, a["currency"], a["issuer"]), De(0))
        elif k == "Payment": self.mover(eu, t["Destination"], t["Amount"])
        elif k == "OfferCancel": self.of.pop((eu, t["OfferSequence"]), None)
        elif k == "OfferCreate":
            g, p = t["TakerGets"], t["TakerPays"]
            if not t.get("Flags", 0) & 0x00020000: self.of[eu, t["Sequence"]] = (g, p); return "tesSUCCESS"
            if self.recusa: self.recusa -= 1; return "tecKILLED"
            for (dono, s), (og, op) in list(self.of.items()):
                if tipo(og) == tipo(p) and tipo(op) == tipo(g) and val(op) / val(og) <= val(g) / val(p):
                    vende = t["Flags"] & 0x00080000; f = val(g) / val(op) if vende else val(p) / val(og); assert f < 1
                    if tipo(g) != "XRP": f = min(f, self.tok.get((eu, *tipo(g)), De(0)) / val(op))
                    self.mover(eu, dono, op, f); self.mover(dono, eu, og, f); return "tesSUCCESS"
            return "tecKILLED"
        return "tesSUCCESS"


NORTH, BTC = "4E4F525448".ljust(40, "0") + ".rA_XRP", "BTC.rB_XRP"


def mesa_de_teste(tmp_path, monkeypatch, L):
    import asyncio
    real = asyncio.sleep
    monkeypatch.setattr(R.time, "sleep", lambda s: None); monkeypatch.setattr("asyncio.sleep", lambda s, *a: real(0))
    def torneira(c, wallet): c.contas.setdefault(wallet.address, dict(xrp=De(0), seq=5))["xrp"] += 100
    monkeypatch.setattr(R, "generate_faucet_wallet", torneira)
    mundo = {k: dict(c=[1.0] * 50, v=[1000.0] * 50, liq=5e6, idade=400, taxa=.003, risco="", nome=n) for k, n in ((NORTH, "NORTH"), (BTC, "BTC"), ("XRP", "XRP"))}
    monkeypatch.setattr(N, "olhar", lambda *a, **k: mundo); hora = [1_798_056_060.0]; monkeypatch.setattr(N.time, "time", lambda: hora[0])
    def passo(rede, **precos):
        for n, (preco, vol) in precos.items():
            m = next(x for x in mundo.values() if x["nome"] == n); m["c"] = m["c"][1:] + [preco]; m["v"] = m["v"][1:] + [vol]
        hora[0] += N.VELA; N.ao_vivo(tmp_path, 1, rede)
        X = json.loads(re.search(r"const X=(\{.*?\}),\$=", (tmp_path / "noite/index.html").read_text()).group(1)); return X, X["passos"][-1]
    return passo, hora


def test_compra_venda_e_ata_na_testnet(tmp_path, monkeypatch):
    L = Ledger(); passo, _ = mesa_de_teste(tmp_path, monkeypatch, L)
    passo(None, NORTH=(1.2, 9000))                                        # já rodava só no papel, com NORTH na carteira
    rede = lambda: R.Rede(tmp_path, lambda: L)
    X, p = passo(rede()); assert X["rede"]["pronto"] and X["rede"]["conf"]["ok"] and len(p["tx"]) == 64
    X, p = passo(rede(), XRP=(1.1, 9000), BTC=(1.3, 9000)); assert [o[0] for o in p["od"]] == ["compra"] * 2 and X["rede"]["conf"]["ok"]
    assert all(L.txs[o[4]][1] == "tesSUCCESS" and L.txs[o[4]][0]["TransactionType"] == "OfferCreate" for o in p["od"])
    X, p = passo(rede(), XRP=(1.8, 9000), BTC=(.5, 9000), NORTH=(.4, 10)); assert len(p["od"]) == 3 and all(len(o[4]) == 64 for o in p["od"]) and X["rede"]["conf"]["ok"]
    ata = json.loads(bytes.fromhex(L.txs[p["tx"]][0]["Memos"][0]["Memo"]["MemoData"])); linha = (tmp_path / "noite_diario.jsonl").read_text().splitlines()[-1]
    assert ata["sha256"] == hashlib.sha256(linha.encode()).hexdigest() and len(ata["ordens"]) == 3 and not L.of
    e = json.loads((tmp_path / "noite_testnet.json").read_text()); assert not e["passos"] and (tmp_path / "noite_testnet.json").stat().st_mode & 0o77 == 0
    assert not any(s in f.read_text() for s in e["sementes"].values() for f in tmp_path.rglob("*") if f.is_file() and "testnet" not in f.name)


def test_queda_no_meio_nao_repete_ordem(tmp_path, monkeypatch):
    L = Ledger(); passo, hora = mesa_de_teste(tmp_path, monkeypatch, L); rede = lambda: R.Rede(tmp_path, lambda: L)
    L.fora = True; X, p = passo(rede()); assert X["rede"]["erro"] and "tx" not in p and p["p"] == 1000     # rede fora: o papel segue
    L.fora = False; passo(rede()); L.cai_depois = "OfferCreate"
    X, p = passo(rede(), NORTH=(1.2, 9000)); assert not p.get("tx") and not X["rede"]["conf"] is None and p["od"]
    L.fora = False; X, p = passo(rede()); assert X["rede"]["conf"]["ok"] and all(q["tx"] for q in X["passos"][-3:]) and len(X["passos"][-2]["od"][0]) == 5
    assert sum(t["TransactionType"] == "OfferCreate" for t, _ in L.txs.values()) == 2
    L.recusa = 1; X, p = passo(rede(), BTC=(1.2, 9000)); assert not p.get("tx") and not L.of
    X, p = passo(rede()); assert X["rede"]["conf"]["ok"] and not L.of


def test_testnet_zerada_e_rede_errada(tmp_path, monkeypatch):
    L = Ledger(); passo, _ = mesa_de_teste(tmp_path, monkeypatch, L); passo(R.Rede(tmp_path, lambda: L), NORTH=(1.2, 9000)); X, _ = passo(R.Rede(tmp_path, lambda: L), XRP=(1.1, 9000))
    velha = X["rede"]["conta"]; L2 = Ledger(); X, p = passo(R.Rede(tmp_path, lambda: L2)); assert X["rede"]["conta"] != velha and X["rede"]["conf"]["ok"] and p["tx"] in L2.txs
    M = Ledger(rede=0); X, p = passo(R.Rede(tmp_path, lambda: M)); assert not M.txs and not M.contas and X["rede"]["erro"]
