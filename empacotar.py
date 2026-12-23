"""Junta o que serve para analisar a prova. As sementes das carteiras ficam de fora, e o pacote é recusado se vazarem."""
import json
import zipfile
from pathlib import Path

R = Path(__file__).parent; S = R / "saida"
A = [a for a in (S / "laudo_testnet.json", S / "diario_testnet.jsonl", S / "testnet.log", S / "laudo_lp.json", R / "dados/pool_fotos.csv") if a.exists()]
cart = S / "carteiras_testnet.json"
sementes = json.loads(cart.read_text())["sementes"].values() if cart.exists() else []
for a in A:
    if any(s in a.read_text() for s in sementes):
        raise SystemExit(f"{a.name} contém semente de carteira: pacote não criado")
with zipfile.ZipFile(S / "resultado_testnet.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for a in A: z.write(a, a.name)
print("Pronto: saida/resultado_testnet.zip com", ", ".join(a.name for a in A))
