"""Suivi des prix de la wishlist et alertes WhatsApp.

Lancement :  python -m suivi_prix.main            (vérifie et envoie les alertes)
             python -m suivi_prix.main --essai    (affiche seulement, n'enregistre rien)
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import requests
import yaml

from .alertes import envoyer_whatsapp
from .extraction import ErreurExtraction, Produit, disponibilite_taille, lire_produit

DOSSIER = Path(__file__).parent
FICHIER_WISHLIST = DOSSIER / "wishlist.yaml"
FICHIER_ETAT = DOSSIER / "etat.json"
ECHECS_AVANT_ALERTE = 3


def charger_wishlist(chemin: Path = FICHIER_WISHLIST) -> list[dict]:
    contenu = yaml.safe_load(chemin.read_text(encoding="utf-8")) or {}
    articles = contenu.get("articles") or []
    valides = []
    for a in articles:
        if not a or not a.get("url") or a.get("prix") is None:
            print(f"Article ignoré (il faut au moins 'url' et 'prix') : {a}")
            continue
        a["prix"] = float(str(a["prix"]).replace(",", "."))
        # "pointure" est accepté comme synonyme de "taille".
        taille = a.get("taille", a.get("pointure"))
        a["taille"] = str(taille) if taille is not None else None
        a["couleur"] = str(a["couleur"]) if a.get("couleur") else None
        valides.append(a)
    return valides


def charger_etat(chemin: Path = FICHIER_ETAT) -> dict:
    if chemin.exists():
        return json.loads(chemin.read_text(encoding="utf-8"))
    return {}


def critere_taille(article: dict) -> str:
    """Ce qu'on cherche parmi les tailles du site : la taille, précédée de la couleur si indiquée."""
    return " ".join(x for x in (article.get("couleur"), article.get("taille")) if x)


def euros(montant: float) -> str:
    return f"{montant:.2f} €".replace(".", ",")


def decider(article: dict, produit: Produit, etat_article: dict) -> tuple[str | None, dict]:
    """Compare le prix lu au prix de référence et prépare le message éventuel.

    Le prix de référence est celui de la wishlist au départ, puis le dernier prix vu :
    on est donc prévenue à chaque nouvelle baisse, mais une seule fois par baisse.
    """
    # Si le prix a été modifié dans la wishlist, on repart de ce nouveau prix.
    if etat_article.get("prix_wishlist") != article["prix"]:
        etat_article = {"prix_wishlist": article["prix"], "dernier_prix": article["prix"]}

    reference = etat_article["dernier_prix"]
    nouveau = produit.prix
    nouvel_etat = {
        **etat_article,
        "dernier_prix": nouveau,
        "nom": produit.nom or article.get("nom"),
        "derniere_verification": datetime.now(timezone.utc).isoformat(timespec="minutes"),
        "echecs": 0,
    }

    if nouveau >= reference - 0.005:
        return None, nouvel_etat

    nom = article.get("nom") or produit.nom or "Article de la wishlist"
    baisse = round((1 - nouveau / reference) * 100)
    taille = article.get("taille")

    if not taille and len(produit.tailles) == 1:
        # Article sans taille (un sac par exemple) : on donne son stock à lui.
        if next(iter(produit.tailles.values())):
            titre, ligne_stock = "🔔 Baisse de prix", "✅ Article en stock"
        else:
            titre, ligne_stock = "🔔 Baisse de prix + rupture de stock", "❌ Article en rupture de stock"
    elif not taille:
        titre, ligne_stock = "🔔 Baisse de prix", None
    else:
        dispo = disponibilite_taille(produit, critere_taille(article))
        if dispo is True:
            titre, ligne_stock = "🔔 Baisse de prix", f"✅ Taille {taille} en stock"
        elif dispo is False:
            titre, ligne_stock = "🔔 Baisse de prix + rupture de stock", f"❌ Taille {taille} en rupture de stock"
        else:
            titre, ligne_stock = "🔔 Baisse de prix", f"❔ Stock de la taille {taille} non vérifiable sur ce site"

    lignes = [f"{titre} : {nom}", f"{euros(reference)} → {euros(nouveau)} (-{baisse} %)"]
    if ligne_stock:
        lignes.append(ligne_stock)
    lignes.append(article["url"])
    return "\n".join(lignes), nouvel_etat


def verifier_tout(essai: bool = False) -> int:
    articles = charger_wishlist()
    etat = charger_etat()
    session = requests.Session()
    nouvel_etat: dict = {}
    nb_alertes = 0

    for article in articles:
        url = article["url"]
        etat_article = etat.get(url, {})
        try:
            produit = lire_produit(url, session)
        except (ErreurExtraction, requests.RequestException) as erreur:
            echecs = etat_article.get("echecs", 0) + 1
            print(f"✗ {url} : {erreur} (échec n°{echecs})")
            nouvel_etat[url] = {**etat_article, "echecs": echecs}
            if echecs == ECHECS_AVANT_ALERTE and not essai:
                nom = article.get("nom") or etat_article.get("nom") or url
                envoyer_whatsapp(
                    f"⚠️ Suivi de prix : impossible de lire « {nom} » "
                    f"depuis {echecs} vérifications ({erreur}).\n{url}"
                )
            continue

        message, nouvel_etat[url] = decider(article, produit, etat_article)
        taille = article.get("taille")
        info_taille = ""
        if taille:
            dispo = disponibilite_taille(produit, critere_taille(article))
            info_taille = {True: f", taille {taille} en stock", False: f", taille {taille} en rupture"}.get(
                dispo, f", taille {taille} : stock inconnu"
            )
        print(f"✓ {produit.nom or url} : {euros(produit.prix)} [{produit.source}{info_taille}]")

        if message:
            nb_alertes += 1
            if essai:
                print("(essai) alerte qui serait envoyée :\n" + message)
            else:
                envoyer_whatsapp(message)

    if not essai:
        FICHIER_ETAT.write_text(json.dumps(nouvel_etat, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(articles)} article(s) vérifié(s), {nb_alertes} alerte(s).")
    return 0


if __name__ == "__main__":
    parseur = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parseur.add_argument("--essai", action="store_true", help="affiche les résultats sans envoyer ni enregistrer")
    sys.exit(verifier_tout(essai=parseur.parse_args().essai))
