"""Envoi des alertes WhatsApp via CallMeBot (https://www.callmebot.com).

Mise en place (une seule fois) :
1. Ajoutez le numéro de CallMeBot à vos contacts WhatsApp (il est indiqué sur leur site).
2. Envoyez-lui le message : "I allow callmebot to send me messages".
3. Vous recevez votre clé API (apikey).
4. Dans GitHub : Settings > Secrets and variables > Actions, créez deux secrets :
   CALLMEBOT_PHONE  (votre numéro au format international, ex. +33612345678)
   CALLMEBOT_APIKEY (la clé reçue)

Sans ces deux variables, les messages sont seulement affichés dans la console.
"""

from __future__ import annotations

import os
import time

import requests

URL_CALLMEBOT = "https://api.callmebot.com/whatsapp.php"


def envoyer_whatsapp(message: str) -> bool:
    telephone = os.environ.get("CALLMEBOT_PHONE")
    cle = os.environ.get("CALLMEBOT_APIKEY")

    print("----- Alerte -----")
    print(message)
    print("------------------")

    if not telephone or not cle:
        print("(CALLMEBOT_PHONE / CALLMEBOT_APIKEY absents : message non envoyé)")
        return False

    for essai in range(3):
        try:
            r = requests.get(
                URL_CALLMEBOT,
                params={"phone": telephone, "text": message, "apikey": cle},
                timeout=30,
            )
            if r.status_code == 200:
                time.sleep(3)  # CallMeBot limite le nombre de messages rapprochés
                return True
            print(f"CallMeBot a répondu {r.status_code}")
        except requests.RequestException as erreur:
            print(f"Erreur d'envoi WhatsApp : {erreur}")
        time.sleep(5 * (essai + 1))
    return False
