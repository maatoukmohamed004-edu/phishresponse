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

   # ---------- Partie 2 : Étape 1 Campagne ----------
from datetime import datetime


def format_date(valeur):
    """Transforme 2026-11-25T02:07:33 en 25/11/2026 02:07."""
    if not valeur:
        return "n/a"
    try:
        return datetime.fromisoformat(str(valeur)).strftime("%d/%m/%Y %H:%M")
    except ValueError:
        return str(valeur)


st.header("Étape 1 – Campagne")

campagne = incident.get("campaign", {})
nb_emails = campagne.get("size", len(campagne.get("email_ids", [])))

col1, col2, col3 = st.columns(3)
col1.metric("Emails dans la campagne", nb_emails)
col2.metric("Premier email", format_date(campagne.get("first_seen")))
col3.metric("Dernier email", format_date(campagne.get("last_seen")))

st.subheader("Exemples d'emails")
exemples = campagne.get("examples", [])
if not exemples:
    st.info("Aucun exemple d'email dans le fichier.")
for ex in exemples:
    with st.container(border=True):
        st.markdown(f"**{ex.get('subject', '(sans sujet)')}**")
        st.caption(ex.get("snippet", ""))     