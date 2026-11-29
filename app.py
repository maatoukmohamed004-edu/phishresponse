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

        # ---------- Partie 3 : Étape 2 Personnes à risque ----------
import pandas as pd

st.header("Étape 2 – Personnes à risque")

ORDRE_RISQUE = {"very high": 0, "high": 1, "medium": 2, "low": 3}
COULEURS_RISQUE = {
    "very high": "#e53935",  # rouge
    "high": "#fb8c00",       # orange
    "medium": "#fdd835",     # jaune
    "low": "#43a047",        # vert
}

personnel = pd.DataFrame(incident.get("users", []))

if personnel.empty:
    st.info("Aucun utilisateur dans le fichier.")
else:
    afficher_tout = st.checkbox("Afficher tout le personnel")

    if not afficher_tout and "status" in personnel.columns:
        personnel = personnel[personnel["status"] != "received"]

    # Tri : risque le plus élevé d'abord
    personnel = personnel.assign(
        _ordre=personnel["risk"].map(ORDRE_RISQUE).fillna(99)
    ).sort_values("_ordre").drop(columns="_ordre")

    # Les preuves (liste) deviennent du texte simple
    if "evidence" in personnel.columns:
        personnel["evidence"] = personnel["evidence"].apply(
            lambda e: ", ".join(e) if isinstance(e, list) else e
        )

    def colorer_risque(valeur):
        couleur = COULEURS_RISQUE.get(valeur)
        if couleur is None:
            return ""
        texte = "black" if valeur == "medium" else "white"
        return f"background-color: {couleur}; color: {texte}"

    st.caption(f"{len(personnel)} personne(s) affichée(s)")
    st.dataframe(
        personnel.style.map(colorer_risque, subset=["risk"]),
        width="stretch",
        hide_index=True,
    )

st.subheader("Dossiers patients consultés")
patients = pd.DataFrame(incident.get("patients_accessed", []))

if patients.empty:
    st.info("Aucun dossier patient consulté.")
else:
    nb_high = int((patients["sensitivity"] == "high").sum())
    st.metric("Dossiers de sensibilité « high »", nb_high)
    st.dataframe(patients, width="stretch", hide_index=True)

    # ---------- Partie 4 : Étape 3 Chronologie ----------
import plotly.express as px

st.header("Étape 3 – Chronologie")

chronologie = pd.DataFrame(incident.get("timeline", []))

if chronologie.empty:
    st.info("Aucun événement dans la chronologie.")
else:
    chronologie["time"] = pd.to_datetime(chronologie["time"], errors="coerce")
    chronologie = chronologie.sort_values("time").reset_index(drop=True)

    if "evidence" not in chronologie.columns:
        chronologie["evidence"] = ""
    chronologie["evidence"] = chronologie["evidence"].apply(
        lambda e: ", ".join(e) if isinstance(e, list) else str(e)
    )

    # Les points sont alternés sur 3 hauteurs pour que les textes ne se chevauchent pas
    chronologie["niveau"] = [i % 3 for i in range(len(chronologie))]

    try:
        fig = px.scatter(
            chronologie,
            x="time",
            y="niveau",
            hover_data={"event": True, "evidence": True, "time": True, "niveau": False},
        )
        fig.update_traces(marker=dict(size=14, color="#e53935"))
        fig.update_yaxes(visible=False, range=[-1, 3])
        fig.update_xaxes(title="Heure")
        fig.update_layout(height=320, margin=dict(l=10, r=10, t=10, b=10))
        st.plotly_chart(fig, width="stretch")
    except Exception:
        st.warning("Graphique indisponible, affichage en tableau.")

    with st.expander("Voir la chronologie en tableau"):
        tableau = chronologie[["time", "event", "evidence"]].copy()
        tableau["time"] = tableau["time"].dt.strftime("%d/%m/%Y %H:%M")
        tableau.columns = ["Heure", "Événement", "Preuve"]
        st.dataframe(tableau, width="stretch", hide_index=True)

        # ---------- Partie 5 : Étape 4 Actions ----------
st.header("Étape 4 – Actions")
st.caption("Ces actions sont des propositions. Rien n'est exécuté automatiquement.")

if "approbations" not in st.session_state:
    st.session_state["approbations"] = {}

actions = sorted(incident.get("actions", []), key=lambda a: a.get("priority", 99))

if not actions:
    st.info("Aucune action proposée.")

for i, action in enumerate(actions):
    action_id = str(action.get("id", i))
    heure = st.session_state["approbations"].get(action_id)

    with st.container(border=True):
        col_texte, col_bouton = st.columns([5, 1])
        with col_texte:
            st.markdown(f"**Priorité {action.get('priority', '?')} – {action.get('title', '')}**")
            st.caption(action.get("why", ""))
            if heure:
                st.success(f"✅ Approuvé par Youssef à {heure}")
        with col_bouton:
            if not heure:
                if st.button("Approuver", key=f"approuver_{action_id}"):
                    st.session_state["approbations"][action_id] = datetime.now().strftime("%H:%M")
                    st.rerun()

                    # ---------- Partie 6 : Étape 5 Rapports ----------
import re

st.header("Étape 5 – Rapports")

# Une citation = du texte entre crochets, par exemple [auth.csv#17] ou [E1042, auth.csv#3]
MOTIF_CITATION = re.compile(r"\[([^\[\]]+)\]")


def citations_en_gris(texte):
    """Met les citations entre crochets en petit texte gris."""
    return MOTIF_CITATION.sub(
        lambda m: f"<span style='color:#9e9e9e;font-size:0.8em'>[{m.group(1)}]</span>",
        texte,
    )


rapports = incident.get("reports", {})
ONGLETS = [
    ("Direction", "director"),
    ("Personnel", "staff"),
    ("Patients", "patients"),
    ("Agence", "agency"),
]

onglets = st.tabs([nom for nom, _ in ONGLETS])
for onglet, (nom, cle) in zip(onglets, ONGLETS):
    with onglet:
        texte = rapports.get(cle)
        if not texte:
            st.info("Aucun texte pour ce rapport.")
            continue
        for paragraphe in str(texte).split("\n"):
            if paragraphe.strip():
                st.markdown(citations_en_gris(paragraphe), unsafe_allow_html=True)

                # ---------- Partie 7 (bonus) : raisonnement des agents ----------
# ---------- Cas normal : ce que le programme n'a PAS signalé ----------
st.header("Cas normal – ce que le programme N'A PAS signalé")

chemin_normal = DATA_FOLDER / "normal_cases.json"

try:
    with open(chemin_normal, encoding="utf-8") as f:
        cas_normaux = json.load(f)
    if not isinstance(cas_normaux, dict):
        raise ValueError("format inattendu")
except Exception:
    cas_normaux = None
    st.info("Fichier normal_cases.json absent")

if cas_normaux is not None:
    try:
        def val(ligne, cle):
            """Valeur d'un champ, ou texte vide s'il manque."""
            if not isinstance(ligne, dict):
                return ""
            v = ligne.get(cle)
            return "" if v is None else v

        def heure_hhmm(valeur):
            """2026-11-27T02:14:26 -> 02:14"""
            if not valeur:
                return ""
            try:
                return datetime.fromisoformat(str(valeur)).strftime("%H:%M")
            except ValueError:
                return str(valeur)[11:16]

        # 1. Trois chiffres lus dans "summary"
        resume = cas_normaux.get("summary") or {}
        c1, c2, c3 = st.columns(3)
        c1.metric("Connexions de nuit (27 nov, 00h–05h)", resume.get("night_logins", "–"))
        c2.metric("Signalées", resume.get("flagged", "–"))
        c3.metric("Innocents signalés", resume.get("innocent_flagged", "–"))

        # 2. Tableau des connexions de nuit
        connexions = [c for c in (cas_normaux.get("night_logins") or []) if isinstance(c, dict)]
        connexions = sorted(connexions, key=lambda c: str(c.get("time") or ""))

        if not connexions:
            st.info("Aucune connexion de nuit dans le fichier.")
        else:
            tableau_nuit = pd.DataFrame(
                {
                    "Heure": [heure_hhmm(c.get("time")) for c in connexions],
                    "Employé": [val(c, "name") for c in connexions],
                    "Rôle": [val(c, "role") for c in connexions],
                    "Horaire": [val(c, "shift") for c in connexions],
                    "Ville": [val(c, "city") for c in connexions],
                    "Appareil": [val(c, "device") for c in connexions],
                    "Statut": [
                        "🔴 Suspect" if c.get("flagged") is True else "✅ Normal"
                        for c in connexions
                    ],
                    "Verdict": [val(c, "verdict") for c in connexions],
                    "Preuve": [val(c, "evidence") for c in connexions],
                }
            )

            # Lignes à mettre en évidence (la médecin de nuit du cas démo)
            ID_CAS_DEMO = "U029"
            lignes_demo = {i for i, c in enumerate(connexions) if c.get("user_id") == ID_CAS_DEMO}

            def surligner_ligne(ligne):
                if ligne.name in lignes_demo:
                    return ["background-color: #d6e9ff; color: black; font-weight: bold"] * len(ligne)
                return [""] * len(ligne)

            def colorer_statut(valeur):
                if valeur == "🔴 Suspect":
                    return "background-color: #e53935; color: white"
                if valeur == "✅ Normal":
                    return "background-color: #43a047; color: white"
                return ""

            st.dataframe(
                tableau_nuit.style.apply(surligner_ligne, axis=1).map(colorer_statut, subset=["Statut"]),
                hide_index=True,
                width="stretch",
            )

        # 3. Explication sous le tableau
        st.info(
            "Dr Cyrine Belhaj (U029) se connecte à 02:14, la même heure que l'attaquant, "
            "mais c'est son horaire de nuit, depuis Tunis, sur son PC habituel : pas d'alerte."
        )

        # 4. Emails proches mais hors campagne
        with st.expander("Emails proches mais PAS dans la campagne"):
            proches = [e for e in (cas_normaux.get("near_miss_emails") or []) if isinstance(e, dict)]
            if not proches:
                st.info("Aucun email proche dans le fichier.")
            else:
                tableau_proches = pd.DataFrame(
                    {
                        "Email": [val(e, "email_id") for e in proches],
                        "Sujet": [val(e, "subject") for e in proches],
                        "Similarité": [val(e, "similarity") for e in proches],
                        "Score phishing": [val(e, "phish_score") for e in proches],
                        "Verdict": [val(e, "verdict") for e in proches],
                    }
                )
                st.dataframe(tableau_proches, hide_index=True, width="stretch")
    except Exception:
        st.info("Les cas normaux n'ont pas pu être affichés.")
st.header("Transparence")

chemin_trace = DATA_FOLDER / "agent_trace.jsonl"

with st.expander("Voir le raisonnement des agents"):
    if not chemin_trace.exists():
        st.info("Aucune trace d'agents disponible (output/agent_trace.jsonl).")
    else:
        etapes = []
        with open(chemin_trace, encoding="utf-8") as f:
            for ligne in f:
                ligne = ligne.strip()
                if ligne:
                    try:
                        etapes.append(json.loads(ligne))
                    except json.JSONDecodeError:
                        pass

        if not etapes:
            st.info("La trace des agents est vide.")

        for numero, etape in enumerate(etapes, start=1):
            with st.container(border=True):
                badge = " 🔄 *plan B (fonction Python)*" if etape.get("fallback") else ""
                outil = etape.get("tool")
                texte_outil = f" · `{outil}`" if outil else ""
                st.markdown(f"**{numero}. {etape.get('agent', '?')}**{texte_outil}{badge}")
                st.markdown(citations_en_gris(str(etape.get("summary", ""))), unsafe_allow_html=True)

                duree = etape.get("duration_s")
                if duree is not None:
                    st.caption(f"Durée : {duree} s")

                if etape.get("reason"):
                    st.caption(f"Raison du plan B : {etape['reason']}")

                rejetees = etape.get("rejected_sentences") or []
                if rejetees:
                    st.warning(f"{len(rejetees)} phrase(s) rejetée(s) par le contrôle des citations")
                    for phrase in rejetees:
                        st.caption(f"✗ {phrase}")