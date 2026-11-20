"""Vérification 8 seule, répétée : les probabilités rendues selon la
température (voir le README). Usage : `python exps/sglang_verifs/temperatures.py`."""

import math
import sys

from verifs import Client

sys.stdout.reconfigure(encoding="utf-8")
client = Client("http://localhost:30000")
digits = [client.tokenize(str(d))[0] for d in range(1, 6)]
question = [{"role": "user", "content":
             "Choisis un chiffre entre 1 et 5. Réponds par un seul chiffre."}]
ids = client.render(question, True)
for temperature in (0.0, 1.0, 0.5, 2.0, 1e-5, 0.0, 1.0, 0.0, 1.0):
    out = client.generate(ids, {"max_new_tokens": 1, "temperature": temperature},
                          return_logprob=True, token_ids_logprob=digits, top_logprobs_num=3)
    items = (out["meta_info"].get("output_token_ids_logprobs") or [[]])[0]
    probs = {item[1]: f"{math.exp(item[0]):.4f}" for item in items if item[0] is not None}
    top = (out["meta_info"].get("output_top_logprobs") or [[]])[0]
    tops = [(t[1], f"{math.exp(t[0]):.4f}") for t in top if t[0] is not None]
    print(f"température {temperature} : {probs} ; meilleurs : {tops}")
