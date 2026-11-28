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
sujet = incident.get("reported_subject")

with st.container(border=True):
    st.markdown(f"**Identifiant :** {email_id}")
    if sujet:
        st.markdown(f"**Sujet :** {sujet}")