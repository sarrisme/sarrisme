# Suivi des prix de ma wishlist 👗

Ce suivi vérifie 3 fois par jour les prix des articles de ma wishlist et m'envoie une alerte WhatsApp dès qu'un prix baisse.

## Les alertes

| Situation au moment de la baisse | Message reçu |
|---|---|
| Ma taille est en stock | 🔔 **Baisse de prix** + ✅ taille en stock |
| Ma taille est en rupture | 🔔 **Baisse de prix + rupture de stock** + ❌ taille en rupture |
| Le site ne donne pas le stock par taille | 🔔 **Baisse de prix** + ❔ stock non vérifiable |
| La page ne peut plus être lue depuis 3 vérifications | ⚠️ alerte technique |

Le prix de référence est celui que j'indique dans la wishlist, puis le dernier prix vu. Je suis donc prévenue une fois par baisse, et de nouveau si le prix baisse encore.

## Ajouter un article

Je modifie [`wishlist.yaml`](wishlist.yaml) directement sur GitHub (icône crayon) :

```yaml
articles:
  - url: https://www.exemple.com/produit/veste-en-laine
    prix: 249
    taille: "38"
    nom: Veste en laine
```

`taille` sert aussi pour la pointure. Je l'écris comme sur le site : `"38"`, `"S"`, `"38.5"`…

## Mise en place de WhatsApp (une seule fois)

1. Je suis les instructions sur [callmebot.com](https://www.callmebot.com/blog/free-api-whatsapp-messages/) pour obtenir ma clé API.
2. Dans le dépôt GitHub, je vais dans **Settings → Secrets and variables → Actions → New repository secret** et j'ajoute :
   - `CALLMEBOT_PHONE` : mon numéro au format international (ex. `+33612345678`)
   - `CALLMEBOT_APIKEY` : la clé reçue

## Lancer à la main

- Sur GitHub, onglet **Actions → Suivi des prix de la wishlist → Run workflow**.
- Sur mon ordinateur, sans envoyer de message ni enregistrer de prix :

```bash
pip install -r suivi_prix/requirements.txt
python -m suivi_prix.main --essai
```

## Sites compatibles (testés le 21/12/2026)

| Marque | Prix | Stock par taille | Remarque |
|---|---|---|---|
| Maje (fr.maje.com) | ✅ | ✅ | |
| Claudie Pierlot (fr.claudiepierlot.com) | ✅ | ✅ | |
| ba&sh (ba-sh.com/fr/fr) | ✅ | ✅ | |
| Moon Boot | ✅ | ✅ | indiquer aussi `couleur` |
| Surprise Paris | ✅ | ✅ | |
| Polène | ✅ | ✅ (stock du sac) | pas de taille à indiquer |
| Trench & Coat | ✅ | ✅ | |
| Bobbies | ❌ | ❌ | site protégé contre les robots (Cloudflare) |
| Balzac | ❌ | ❌ | site protégé contre les robots (Cloudflare) |
| Sézane | ❌ | ❌ | site protégé contre les robots (DataDome) |
| Comptoir des Cotonniers | ❌ | ❌ | site protégé contre les robots (Akamai) |
| Uniqlo | ❌ | ❌ | site protégé contre les robots (Akamai) |
| Madewell | ❌ | ❌ | site protégé contre les robots (Akamai) |
| Oysho | ❌ | ❌ | site protégé contre les robots (Akamai) |

Pour les sites protégés, le script m'envoie l'alerte ⚠️ au bout de 3 échecs.

## Comment les prix sont lus

1. Pour les boutiques Shopify (Moon Boot, Polène, Surprise Paris, Trench & Coat), le script lit le JSON du produit, qui donne chaque taille et sa disponibilité.
2. Pour Maje et Claudie Pierlot, il lit l'adresse « Product-Variation » du site, qui donne le stock de chaque taille.
3. Sinon, il lit les données schema.org que les sites publient pour Google Shopping, complétées par la liste des tailles de la page (ba&sh).
4. En dernier recours, il lit la balise meta du prix, qui ne donne pas les tailles.
