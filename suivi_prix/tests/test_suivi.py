import json

from suivi_prix.extraction import (
    Produit,
    analyser_html,
    correspond_taille,
    depuis_shopify,
    disponibilite_taille,
    lire_prix,
)
from suivi_prix.main import decider


def page(*objets):
    scripts = "".join(f'<script type="application/ld+json">{json.dumps(o)}</script>' for o in objets)
    return f"<html><head>{scripts}</head><body></body></html>"


# --- Lecture des prix et des tailles ---------------------------------------

def test_lire_prix():
    assert lire_prix("129,00 €") == 129.0
    assert lire_prix("1 299,90") == 1299.9
    assert lire_prix("1,299.90") == 1299.9
    assert lire_prix(85) == 85.0
    assert lire_prix("") is None


def test_correspond_taille():
    assert correspond_taille("38", "FR 38")
    assert correspond_taille("38", "Noir / 38")
    assert not correspond_taille("38", "138")
    assert not correspond_taille("S", "XS")
    assert correspond_taille("38.5", "EU 38.5")
    assert correspond_taille("38,5", "38,5")


def test_schema_product_group():
    html = page({
        "@context": "https://schema.org",
        "@type": "ProductGroup",
        "name": "Bottines Léa",
        "hasVariant": [
            {"@type": "Product", "size": "37", "offers": {"price": "189.00", "availability": "https://schema.org/InStock"}},
            {"@type": "Product", "size": "38", "offers": {"price": "189.00", "availability": "https://schema.org/OutOfStock"}},
        ],
    })
    produit = analyser_html(html)
    assert produit.prix == 189.0
    assert produit.nom == "Bottines Léa"
    assert disponibilite_taille(produit, "37") is True
    assert disponibilite_taille(produit, "38") is False
    assert disponibilite_taille(produit, "41") is None


def test_schema_product_avec_offres_et_graph():
    html = page({
        "@graph": [
            {"@type": "WebPage"},
            {
                "@type": "Product",
                "name": "Trench",
                "offers": [
                    {"@type": "Offer", "name": "Trench - S", "price": 295, "availability": "InStock"},
                    {"@type": "Offer", "name": "Trench - M", "price": 295, "availability": "SoldOut"},
                ],
            },
        ]
    })
    produit = analyser_html(html)
    assert produit.prix == 295.0
    assert disponibilite_taille(produit, "S") is True
    assert disponibilite_taille(produit, "M") is False


def test_meta_en_secours():
    html = '<html><head><meta property="product:price:amount" content="59.90"></head></html>'
    produit = analyser_html(html)
    assert produit.prix == 59.9
    assert produit.tailles == {}


def test_shopify():
    produit = depuis_shopify({
        "title": "Pull",
        "price": 12900,
        "variants": [
            {"public_title": "XS", "available": True, "price": 12900},
            {"public_title": "M", "available": False, "price": 12900},
        ],
    })
    assert produit.prix == 129.0
    assert disponibilite_taille(produit, "XS") is True
    assert disponibilite_taille(produit, "M") is False


# --- Décision d'alerte -------------------------------------------------------

ARTICLE = {"url": "https://exemple.com/p", "prix": 200.0, "taille": "38", "nom": "Veste"}


def test_pas_de_baisse_pas_d_alerte():
    message, etat = decider(ARTICLE, Produit(nom="Veste", prix=200.0, tailles={"38": True}), {})
    assert message is None
    assert etat["dernier_prix"] == 200.0


def test_baisse_taille_en_stock():
    message, etat = decider(ARTICLE, Produit(nom="Veste", prix=150.0, tailles={"38": True}), {})
    assert message.startswith("🔔 Baisse de prix : Veste")
    assert "200,00 € → 150,00 € (-25 %)" in message
    assert "✅ Taille 38 en stock" in message
    assert etat["dernier_prix"] == 150.0


def test_baisse_taille_en_rupture():
    message, _ = decider(ARTICLE, Produit(nom="Veste", prix=150.0, tailles={"38": False, "40": True}), {})
    assert message.startswith("🔔 Baisse de prix + rupture de stock")
    assert "❌ Taille 38 en rupture de stock" in message


def test_baisse_stock_inconnu():
    message, _ = decider(ARTICLE, Produit(nom="Veste", prix=150.0), {})
    assert "non vérifiable" in message


def test_une_seule_alerte_par_baisse_puis_nouvelle_baisse():
    produit = Produit(nom="Veste", prix=150.0, tailles={"38": True})
    _, etat = decider(ARTICLE, produit, {})
    message, etat = decider(ARTICLE, produit, etat)
    assert message is None  # même prix : pas de nouvelle alerte
    message, _ = decider(ARTICLE, Produit(nom="Veste", prix=120.0, tailles={"38": True}), etat)
    assert "150,00 € → 120,00 €" in message


def test_prix_modifie_dans_la_wishlist():
    _, etat = decider(ARTICLE, Produit(nom="Veste", prix=150.0), {})
    nouvel_article = {**ARTICLE, "prix": 180.0}
    message, _ = decider(nouvel_article, Produit(nom="Veste", prix=170.0), etat)
    assert "180,00 € → 170,00 €" in message


# --- Sites Salesforce Commerce Cloud et couleurs -----------------------------

def test_sfcc():
    import base64
    from suivi_prix.extraction import depuis_sfcc, url_variation_sfcc

    adresse = "https://fr.exemple.com/on/demandware.store/Sites-X/fr_FR/Product-Variation?pid=ABC"
    html = f'<html>demandware<button data-href="{base64.b64encode(adresse.encode()).decode()}">36</button></html>'
    assert url_variation_sfcc(html, "https://fr.exemple.com/p/abc.html") == adresse

    produit = depuis_sfcc({"product": {
        "productName": "Manteau",
        "price": {"sales": {"value": 475}},
        "variationAttributes": [
            {"id": "color", "values": [{"displayValue": "Noir", "selectable": True}]},
            {"id": "size", "values": [
                {"displayValue": "36", "selectable": True},
                {"displayValue": "38", "selectable": False},
            ]},
        ],
    }})
    assert produit.prix == 475.0
    assert disponibilite_taille(produit, "36") is True
    assert disponibilite_taille(produit, "38") is False


def test_couleur_et_taille():
    produit = Produit(nom="Boots", prix=360.0, tailles={
        "BLACK/OFF WHITE / 38": False,
        "GREY / 38": True,
    })
    assert disponibilite_taille(produit, "38") is True  # au moins une couleur en stock
    assert disponibilite_taille(produit, "black 38") is False
    assert disponibilite_taille(produit, "grey 38") is True


def test_article_sans_taille_en_rupture():
    article = {"url": "https://exemple.com/sac", "prix": 480.0, "taille": None, "nom": "Sac"}
    message, _ = decider(article, Produit(nom="Sac", prix=400.0, tailles={"Default Title": False}), {})
    assert message.startswith("🔔 Baisse de prix + rupture de stock")
    assert "❌ Article en rupture de stock" in message


def test_liste_tailles_dans_la_page():
    html = page({"@type": "Product", "name": "Chelsea boots", "offers": {"price": "395", "availability": "InStock"}})
    html = html.replace("<body></body>", """<body><div id="pdp-sizes"><ul>
        <li class="Product-variationsItem Product-sizesItem selectable" data-input-value="39">39</li>
        <li class="Product-variationsItem Product-sizesItem selectable noStock" data-input-value="40">40 Épuisé</li>
    </ul></div></body>""")
    produit = analyser_html(html)
    assert produit.prix == 395.0
    assert disponibilite_taille(produit, "39") is True
    assert disponibilite_taille(produit, "40") is False
