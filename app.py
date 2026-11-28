import json
from pathlib import Path

import streamlit as st

DATA_FOLDER = Path("output")

st.set_page_config(page_title="PhishResponse", layout="wide")


@st.cache_data
def charger_incident():
    chemin = DATA_FOLDER / "incident.json"
    with open(chemin, encoding="utf-8") as f:
        return json.load(f)


try:
    incident = charger_incident()
except FileNotFoundError:
    st.error("Fichier output/incident.json introuvable. Faites un Pull dans GitHub Desktop.")
    st.stop()

# ---------- Partie 1 : en-tête ----------
st.title("PhishResponse – Clinique Ibn Sina")

st.subheader("Email signalé")
email_id = incident.get("reported_email_id", "inconnu")
exemples_campagne = incident.get("campaign", {}).get("examples", [])

# Cherche l'email signalé parmi les exemples de la campagne
exemple_signale = next(
    (ex for ex in exemples_campagne if ex.get("email_id") == email_id), None
)

with st.container(border=True):
    st.markdown(f"**Identifiant :** {email_id}")
    if exemple_signale:
        st.markdown(f"**Sujet :** {exemple_signale.get('subject', '(sans sujet)')}")
    elif exemples_campagne:
        st.markdown(
            f"**Exemple de la campagne :** {exemples_campagne[0].get('subject', '(sans sujet)')}"
        )