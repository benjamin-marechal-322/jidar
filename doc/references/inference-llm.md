# **Fonctionnement et optimisation de l'inférence LLM (synthèse Claude AI)**

## **1\. Pipeline de génération d'un token**

1. **Tokenisation** : texte → IDs numériques (rapide, \~100-150 ms pour 100K tokens, négligeable face au reste).  
2. **Embedding** : IDs → vecteurs \+ encodage de position.  
3. **Prefill** : passage de tout le prompt à travers les couches du transformer. **Compute-bound**, coût quadratique en longueur de contexte (atténué par FlashAttention).  
4. **Génération token par token (decoding)** : **memory-bound** — dominé par la lecture des poids du modèle depuis la VRAM, pas par le calcul. Vitesse quasi indépendante de la longueur du contexte (hors attention).

## **2\. Le KV cache**

* Pour chaque token et chaque couche d'attention, on calcule et stocke une **Clé (K)** et une **Valeur (V)**. Le **Query (Q)** n'est pas stocké.  
* Ces valeurs sont figées une fois calculées → réutilisables sans recalcul pour les tokens suivants : c'est le **KV cache**.  
* Taille par token ≈ `2 × nb_couches_attention × nb_têtes_KV × dim_tête × octets`.  
* Le **GQA** (moins de têtes KV que de têtes Q) et les **architectures hybrides** (ex. Qwen 3.6 : seule 1 couche sur 4 fait de l'attention classique, les autres utilisent un état de taille constante type DeltaNet) réduisent fortement cette taille — jusqu'à un facteur 10+ vs une attention complète classique.

## **3\. Causalité : la contrainte structurelle**

* Le K/V d'un token dépend (indirectement) de tous les tokens qui le précèdent.  
* **Modifier un élément au milieu du contexte invalide tout le KV cache situé après** → recalcul complet de cette partie.  
* Modifier/ajouter en **fin de contexte** ne coûte que le traitement de la partie ajoutée (prefix caching).  
* **Implication pratique** : placer le contenu stable en début de prompt, le contenu variable en fin.  
* Limitation partagée par tous les LLM autorégressifs actuels (GPT, Claude, Llama, Qwen...). Contournements existants : RAG, prompt caching, recherche sur le cache par segments (perte de qualité), architectures à état (Mamba/RWKV, avec un problème d'édition similaire).

## **4\. Budget VRAM (ex. RTX 5090, 32 Go)**

VRAM totale × gpu\_memory\_utilization (défaut 0.9 sous vLLM)  
   − poids du modèle (dépend de la quantization : Q4 ≈ params × 0.5 octet)  
   − overhead interne (\~1 Go)  
   \= VRAM disponible pour le KV cache

* Le KV cache croît **linéairement** avec la longueur du contexte, et se multiplie par le nombre de conversations actives simultanément en VRAM.  
* Les architectures hybrides/GQA changent radicalement ce budget (ex. Qwen 3.6 35B-A3B : contexte natif 262K entièrement supporté par la VRAM ; Qwen 3.6 27B : VRAM devient limitante avant le contexte natif du modèle).

## **5\. Offloading CPU / cache hiérarchique**

* Offload des **poids** : ralentissement sévère (5-20x), car le PCIe est bien plus lent que la VRAM.  
* Offload du **KV cache** : coût plus modéré, viable pour gérer plusieurs conversations sans toutes les garder en VRAM.  
* **Stratégie "write-through" / non-éviction** : le KV cache réside en permanence en RAM CPU (source de vérité) ; le GPU n'en garde qu'une copie de travail. Évincer du GPU devient gratuit (pas de réécriture nécessaire), car le KV cache est immuable. Implémenté notamment par **LMCache** (intégré à vLLM).  
* Quantization du KV cache (8/4 bits) : alternative à l'offload, sans coût de latence PCIe.

## **6\. Continuous batching (traitement de plusieurs conversations en parallèle)**

* Comme le decoding est memory-bound, traiter plusieurs séquences en même temps réutilise la même lecture de poids → **débit total qui augmente presque linéairement** avec le nombre de conversations actives, sans coût proportionnel.  
* **vLLM / SGLang** : batching dynamique natif et automatique (insertion/retrait de séquences à la volée), plus prefix caching automatique par hash de blocs.  
* **llama.cpp / Ollama** : batching plus manuel/limité (slots à configurer).  
* Points de vigilance :  
  * Latence par requête variable selon la charge du batch (pas de garantie de constance).  
  * Un nouveau prefill (contexte long) peut ralentir temporairement les autres conversations actives.  
  * Si la VRAM est saturée : mise en file d'attente, voire préemption (swap CPU ou recomputation) des séquences en cours.  
  * Débit global ≠ latence perçue par un utilisateur donné : les deux se surveillent séparément.  
  * Leviers vLLM : `gpu_memory_utilization`, `max_num_seqs`.

## **7\. Tokenisation : limites et optimisation**

* Un token BPE standard ne peut **pas** contenir plusieurs mots non-blancs séparés par des espaces (grâce à la pré-tokenisation par regex qui empêche toute fusion inter-mots). Exception : approches de recherche comme SuperBPE.  
* Conséquence pratique : concaténer soi-même des tokens déjà calculés (préfixe stable \+ suite nouvelle) est fiable, avec un seul point de vigilance possible à la jonction (dernier token du préfixe / premier token de la suite).  
* Optimisation utile quand : on repaie la tokenisation d'un **gros préfixe commun** un grand nombre de fois pour un travail utile minime (ex. générer un seul token pour chacune de 20 variantes d'un même contexte de 100K tokens). Dans ce cas, tokeniser une fois et réutiliser les IDs élimine un coût qui devient dominant.  
* Dans le cas général (peu d'appels, ou génération de nombreux tokens par appel), le coût de tokenisation reste négligeable face au prefill/decoding — pas la peine d'optimiser.

## **8\. Recommandations retenues pour le projet (JDR humains \+ IA)**

*Note (novembre 2026) : recommandations antérieures à la phase 4a. Les attentes et choix actuels sont dans `doc/service-llm.md`.*

* Modèle envisagé : **Qwen 3.6 35B-A3B en Q4** (MoE \+ architecture hybride → vitesse élevée et KV cache léger, contexte natif 262K entièrement utilisable sur la VRAM d'une RTX 5090).  
* Alternative : **Qwen 3.6 27B** (dense-hybride, KV cache \~3x plus lourd par token, VRAM devient limitante avant le contexte natif).  
* Serveur d'inférence : **vLLM**, pour son continuous batching natif, son prefix caching automatique, et son intégration avec LMCache pour un cache hiérarchique GPU/CPU.  
* Architecture de prompt : fiche de personnage / lore stable en tête, historique \+ notes/souvenirs récents en fin, pour maximiser la réutilisation du cache à chaque tour.

