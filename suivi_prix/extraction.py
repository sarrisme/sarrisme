"""Lecture du prix et du stock par taille sur une page produit.

Méthodes, essayées dans l'ordre :
1. Les boutiques Shopify exposent le produit en JSON (adresse du produit + ".js"),
   avec chaque taille et sa disponibilité. C'est la source la plus fiable.
   Les sites Salesforce Commerce Cloud (Maje, Claudie Pierlot…) ont une adresse
   équivalente ("Product-Variation") qui donne le stock de chaque taille.
2. Les données structurées schema.org (balises <script type="application/ld+json">)
   que la plupart des sites e-commerce publient pour Google Shopping.
3. En dernier recours, les balises meta "product:price:amount" (prix seul, sans tailles).
"""

from __future__ import annotations

import base64
import json
import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from bs4 import BeautifulSoup

EN_TETES = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}

DISPONIBLE = {"instock", "limitedavailability", "onlineonly", "instoreonly", "preorder", "presale"}
INDISPONIBLE = {"outofstock", "soldout", "discontinued", "backorder"}


class ErreurExtraction(Exception):
    """Le prix n'a pas pu être lu sur la page."""


@dataclass
class Produit:
    nom: str | None
    prix: float
    # taille -> True (en stock) / False (rupture). Vide si le site ne donne pas l'info.
    tailles: dict[str, bool] = field(default_factory=dict)
    source: str = ""


# ---------------------------------------------------------------------------
# Outils
# ---------------------------------------------------------------------------

def lire_prix(valeur) -> float | None:
    """Convertit '129,00 €', '1 299.90' ou 129 en nombre."""
    if valeur is None:
        return None
    if isinstance(valeur, (int, float)):
        return float(valeur)
    texte = re.sub(r"[^\d,.]", "", str(valeur))
    if not texte:
        return None
    if "," in texte and "." in texte:
        # Le dernier séparateur est celui des décimales.
        if texte.rfind(",") > texte.rfind("."):
            texte = texte.replace(".", "").replace(",", ".")
        else:
            texte = texte.replace(",", "")
    elif "," in texte:
        texte = texte.replace(",", ".")
    try:
        return float(texte)
    except ValueError:
        return None


def lire_disponibilite(valeur) -> bool | None:
    """'https://schema.org/InStock' -> True, 'OutOfStock' -> False, inconnu -> None."""
    if not valeur:
        return None
    mot = str(valeur).rsplit("/", 1)[-1].lower()
    if mot in DISPONIBLE:
        return True
    if mot in INDISPONIBLE:
        return False
    return None


def _mots(texte: str) -> list[str]:
    texte = texte.lower().replace("½", ".5")
    # "38.5", "38,5" et "1/2" restent d'un bloc ; "noir/38" est coupé en deux mots.
    return re.findall(r"\d+(?:[.,/]\d+)?|[a-z0-9]+", texte)


def correspond_taille(voulue: str, libelle: str) -> bool:
    """'38' correspond à '38', 'FR 38', '38 EU', 'Noir / 38' mais pas à '138' ni '36'."""
    mots_voulus = _mots(str(voulue))
    mots_libelle = _mots(str(libelle))
    if not mots_voulus:
        return False
    return all(m in mots_libelle for m in mots_voulus)


def disponibilite_taille(produit: Produit, taille: str) -> bool | None:
    """True / False si la taille est trouvée, None si on ne peut pas savoir.

    `taille` peut contenir la couleur ("noir 38") quand le site mélange les deux."""
    trouvees = [dispo for libelle, dispo in produit.tailles.items() if correspond_taille(taille, libelle)]
    if not trouvees:
        return None
    return any(trouvees)


# ---------------------------------------------------------------------------
# Méthode 1 : Shopify
# ---------------------------------------------------------------------------

def _url_shopify(url: str) -> str:
    morceaux = urlsplit(url)
    chemin = morceaux.path.rstrip("/")
    return urlunsplit((morceaux.scheme, morceaux.netloc, chemin + ".js", "", ""))


def est_shopify(html: str) -> bool:
    return "cdn.shopify.com" in html or "Shopify.shop" in html


def depuis_shopify(donnees: dict) -> Produit:
    variantes = donnees.get("variants") or []
    tailles: dict[str, bool] = {}
    prix_vus = []
    for v in variantes:
        libelle = v.get("public_title") or v.get("title") or ""
        tailles[libelle] = bool(v.get("available"))
        if v.get("price") is not None:
            prix_vus.append(v["price"])
    prix_centimes = donnees.get("price") if donnees.get("price") is not None else min(prix_vus, default=None)
    if prix_centimes is None:
        raise ErreurExtraction("prix absent du JSON Shopify")
    return Produit(nom=donnees.get("title"), prix=prix_centimes / 100, tailles=tailles, source="shopify")


# ---------------------------------------------------------------------------
# Méthode 1 bis : sites Salesforce Commerce Cloud (Maje, Claudie Pierlot…)
# Chaque bouton de taille pointe vers une adresse "Product-Variation" qui renvoie
# le produit en JSON, avec pour chaque taille l'information "selectable" (commandable).
# ---------------------------------------------------------------------------

def url_variation_sfcc(html: str, url_page: str) -> str | None:
    if "demandware" not in html:
        return None
    soupe = BeautifulSoup(html, "html.parser")
    for bouton in soupe.select("[data-href]"):
        valeur = bouton["data-href"]
        if "Product-Variation" not in valeur:
            try:
                valeur = base64.b64decode(valeur + "=" * (-len(valeur) % 4)).decode("utf-8")
            except (ValueError, UnicodeDecodeError):
                continue
        if "Product-Variation" in valeur:
            return urljoin(url_page, valeur)
    return None


def depuis_sfcc(donnees: dict) -> Produit:
    produit = donnees.get("product") or {}
    prix = produit.get("price") or {}
    valeur = (prix.get("sales") or {}).get("value")
    if valeur is None:
        raise ErreurExtraction("prix absent du JSON Product-Variation")
    tailles: dict[str, bool] = {}
    for attribut in produit.get("variationAttributes") or []:
        if attribut.get("id") != "size":
            continue
        for v in attribut.get("values") or []:
            libelle = v.get("displayValue") or v.get("value")
            if libelle:
                tailles[str(libelle)] = bool(v.get("selectable"))
    return Produit(nom=produit.get("productName"), prix=float(valeur), tailles=tailles, source="sfcc")


# ---------------------------------------------------------------------------
# Méthode 2 : schema.org (JSON-LD)
# ---------------------------------------------------------------------------

def _objets_jsonld(html: str) -> list[dict]:
    soupe = BeautifulSoup(html, "html.parser")
    objets: list[dict] = []
    for balise in soupe.find_all("script", type="application/ld+json"):
        try:
            contenu = json.loads(balise.string or balise.get_text() or "")
        except (json.JSONDecodeError, TypeError):
            continue
        a_traiter = contenu if isinstance(contenu, list) else [contenu]
        while a_traiter:
            obj = a_traiter.pop()
            if isinstance(obj, list):
                a_traiter.extend(obj)
            elif isinstance(obj, dict):
                objets.append(obj)
                if "@graph" in obj:
                    a_traiter.extend(obj["@graph"] if isinstance(obj["@graph"], list) else [obj["@graph"]])
    return objets


def _types(obj: dict) -> set[str]:
    t = obj.get("@type", [])
    return {str(x).lower() for x in (t if isinstance(t, list) else [t])}


def _offres(obj: dict) -> list[dict]:
    offres = obj.get("offers") or []
    offres = offres if isinstance(offres, list) else [offres]
    resultat = []
    for o in offres:
        if not isinstance(o, dict):
            continue
        if "aggregateoffer" in _types(o) and o.get("offers"):
            resultat.extend(x for x in (o["offers"] if isinstance(o["offers"], list) else [o["offers"]]) if isinstance(x, dict))
        else:
            resultat.append(o)
    return resultat


def _prix_offre(offre: dict) -> float | None:
    prix = lire_prix(offre.get("price"))
    if prix is None:
        prix = lire_prix(offre.get("lowPrice"))
    if prix is None and isinstance(offre.get("priceSpecification"), dict):
        prix = lire_prix(offre["priceSpecification"].get("price"))
    return prix


def _libelle_taille(obj: dict) -> str | None:
    taille = obj.get("size")
    if isinstance(taille, dict):
        taille = taille.get("name") or taille.get("value")
    if isinstance(taille, list):
        taille = " ".join(str(t) for t in taille)
    return str(taille) if taille else None


def depuis_jsonld(html: str) -> Produit | None:
    objets = _objets_jsonld(html)
    groupes = [o for o in objets if "productgroup" in _types(o)]
    produits = [o for o in objets if "product" in _types(o)]

    tailles: dict[str, bool] = {}
    prix: list[float] = []
    nom = None

    # Cas A : un ProductGroup avec une variante (Product) par taille.
    for groupe in groupes:
        nom = nom or groupe.get("name")
        variantes = groupe.get("hasVariant") or []
        for v in variantes if isinstance(variantes, list) else [variantes]:
            if not isinstance(v, dict):
                continue
            libelle = _libelle_taille(v) or v.get("name") or v.get("sku") or ""
            for offre in _offres(v):
                p = _prix_offre(offre)
                if p is not None:
                    prix.append(p)
                dispo = lire_disponibilite(offre.get("availability"))
                if dispo is not None and libelle:
                    tailles[str(libelle)] = tailles.get(str(libelle), False) or dispo
        for offre in _offres(groupe):
            p = _prix_offre(offre)
            if p is not None:
                prix.append(p)

    # Cas B : un Product dont les offres correspondent chacune à une taille.
    if not prix:
        for produit in produits:
            nom = nom or produit.get("name")
            libelle_produit = _libelle_taille(produit)
            for offre in _offres(produit):
                p = _prix_offre(offre)
                if p is not None:
                    prix.append(p)
                dispo = lire_disponibilite(offre.get("availability"))
                article = offre.get("itemOffered") if isinstance(offre.get("itemOffered"), dict) else {}
                libelle = (
                    _libelle_taille(offre) or _libelle_taille(article) or libelle_produit
                    or offre.get("name") or offre.get("sku")
                )
                if dispo is not None and libelle:
                    tailles[str(libelle)] = tailles.get(str(libelle), False) or dispo

    if not prix:
        return None
    return Produit(nom=nom, prix=min(prix), tailles=tailles, source="schema.org")


# ---------------------------------------------------------------------------
# Méthode 3 : balises meta
# ---------------------------------------------------------------------------

def depuis_meta(html: str) -> Produit | None:
    soupe = BeautifulSoup(html, "html.parser")
    for nom_balise in ("product:sale_price:amount", "product:price:amount", "og:price:amount"):
        balise = soupe.find("meta", attrs={"property": nom_balise}) or soupe.find("meta", attrs={"name": nom_balise})
        if balise and lire_prix(balise.get("content")) is not None:
            titre = soupe.find("meta", attrs={"property": "og:title"})
            return Produit(
                nom=titre.get("content") if titre else None,
                prix=lire_prix(balise["content"]),
                source="meta",
            )
    return None


# ---------------------------------------------------------------------------
# Point d'entrée
# ---------------------------------------------------------------------------

def tailles_html(html: str) -> dict[str, bool]:
    """Liste des tailles affichée dans la page (ba&sh) : la classe "noStock" marque une taille épuisée."""
    soupe = BeautifulSoup(html, "html.parser")
    tailles: dict[str, bool] = {}
    for li in soupe.select("#pdp-sizes li.Product-sizesItem, .js-Product-sizes li.Product-sizesItem"):
        libelle = li.get("data-input-value") or li.get_text(" ", strip=True).replace("Épuisé", "").strip()
        if libelle:
            tailles[str(libelle)] = "noStock" not in (li.get("class") or [])
    return tailles


def analyser_html(html: str) -> Produit:
    produit = depuis_jsonld(html) or depuis_meta(html)
    if produit is None:
        raise ErreurExtraction("aucun prix trouvé dans la page")
    tailles = tailles_html(html)
    if tailles:
        produit.tailles = tailles
        produit.source += "+page"
    return produit


def lire_produit(url: str, session: requests.Session | None = None) -> Produit:
    session = session or requests.Session()
    reponse = session.get(url, headers=EN_TETES, timeout=30)
    if reponse.status_code != 200:
        raise ErreurExtraction(f"le site a répondu {reponse.status_code}")
    html = reponse.text

    if est_shopify(html):
        try:
            r = session.get(_url_shopify(url), headers=EN_TETES, timeout=30)
            if r.status_code == 200:
                return depuis_shopify(r.json())
        except (requests.RequestException, ValueError, ErreurExtraction):
            pass  # on retombe sur les autres méthodes

    url_variation = url_variation_sfcc(html, reponse.url)
    if url_variation:
        try:
            r = session.get(url_variation, headers={**EN_TETES, "X-Requested-With": "XMLHttpRequest"}, timeout=30)
            if r.status_code == 200:
                return depuis_sfcc(r.json())
        except (requests.RequestException, ValueError, ErreurExtraction):
            pass

    return analyser_html(html)
