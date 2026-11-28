"""Build small practice input files in data/practice/ (same format as the real files).

Fictional data only. All links end in .example. Never touches the real data/ files.
Run: uv run python make_practice.py
"""
import csv
import random

from common import ROOT, SEED, save_jsonl

OUT = ROOT / "data" / "practice"
rng = random.Random(SEED)

FIRST = ["Amine", "Sami", "Yosra", "Ines", "Mehdi", "Rania", "Karim", "Salma", "Hichem", "Nour",
         "Walid", "Asma", "Fares", "Mariem", "Oussama", "Emna", "Bilel", "Sarra", "Anis", "Hela",
         "Skander", "Amira", "Zied", "Olfa", "Rami", "Dorra", "Hamza", "Leila", "Aymen", "Khadija"]
LAST = ["Ben Salah", "Trabelsi", "Gharbi", "Jaziri", "Mansouri", "Bouazizi", "Hammami", "Chaabane",
        "Ayari", "Khelifi", "Sassi", "Mejri", "Dridi", "Ferchichi", "Baccouche", "Zouari", "Kammoun",
        "Mabrouk", "Haddad", "Riahi", "Saidi", "Jebali", "Tlili", "Ouni", "Belhadj"]
ROLES = [  # role, department, weight, night-shift probability
    ("doctor", ["Urgences", "Cardiologie", "Pédiatrie", "Chirurgie", "Maternité"], 60, 0.3),
    ("nurse", ["Urgences", "Cardiologie", "Pédiatrie", "Chirurgie", "Maternité"], 110, 0.35),
    ("lab technician", ["Laboratoire", "Radiologie"], 30, 0.2),
    ("pharmacist", ["Pharmacie"], 15, 0.2),
    ("receptionist", ["Accueil"], 25, 0.2),
    ("administrative", ["Administration", "Facturation", "RH"], 50, 0.0),
    ("IT", ["Informatique"], 10, 0.1),
]
CITIES = ["Tunis"] * 7 + ["Ariana", "Ben Arous", "La Marsa"]


def staff():
    pool = [(r, d, p) for r, d, w, p in ROLES for _ in range(w)]
    rng.shuffle(pool)
    rows, used = [], set()
    for i, (role, depts, p_night) in enumerate(pool[:300], start=1):
        while True:
            fn, ln = rng.choice(FIRST), rng.choice(LAST)
            if (fn, ln) not in used:
                used.add((fn, ln))
                break
        email = f"{fn.lower()}.{ln.lower().replace(' ', '')}@ibnsina-clinic.example"
        rows.append(dict(user_id=f"U{i:03d}", name=f"{fn} {ln}", role=role,
                         department=rng.choice(depts), email=email,
                         shift="night" if rng.random() < p_night else "day",
                         usual_city=rng.choice(CITIES)))
    return rows


def patients():
    rows = []
    for i in range(1, 301):
        rows.append(dict(patient_id=f"P{i:03d}", name=f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                         birthdate=f"{rng.randint(1940, 2020)}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}",
                         sensitivity=rng.choices(["low", "medium", "high"], [50, 30, 20])[0]))
    return rows


def mail(eid, ts, sender, subject, body, urls, label, campaign_id=None, split="train"):
    return dict(email_id=eid, timestamp=ts, sender=sender, recipient_id="U001", subject=subject,
                body=body, urls=urls, label=label, campaign_id=campaign_id, split=split)


CAMP = "CAMP-CNAM-2026"
campaign = [
    mail("C001", "2026-11-20T09:00:00", "service-adherents@cnam-mise-a-jour.example",
         "CNAM : mise à jour obligatoire de votre compte adhérent",
         "Bonjour,\nSuite à la réforme 2026, chaque adhérent doit confirmer ses informations avant le 30 novembre. "
         "Sans mise à jour, vos remboursements seront suspendus.\nConnectez-vous ici avec votre identifiant professionnel : "
         "https://cnam-mise-a-jour.example/login\nCordialement,\nService Adhérents CNAM",
         ["https://cnam-mise-a-jour.example/login"], "phish", CAMP),
    mail("C002", "2026-11-20T09:05:00", "notification@cnam-mise-a-jour.example",
         "Dernier rappel : votre dossier CNAM est incomplet",
         "Madame, Monsieur,\nNotre système indique que votre dossier d'assuré social est incomplet. "
         "Merci de vérifier vos coordonnées bancaires et votre mot de passe sous 48 heures : "
         "https://cnam-mise-a-jour.example/verification\nL'équipe CNAM",
         ["https://cnam-mise-a-jour.example/verification"], "phish", CAMP),
    mail("C003", "2026-11-20T09:10:00", "support@cnam-mise-a-jour.example",
         "Action requise - remboursements des soins du personnel hospitalier",
         "Cher(e) collègue,\nLa CNAM met à jour les comptes du personnel des cliniques partenaires. "
         "Pour continuer à recevoir vos remboursements, validez votre compte avec vos identifiants de la clinique : "
         "https://cnam-mise-a-jour.example/clinique\nMerci de votre collaboration.",
         ["https://cnam-mise-a-jour.example/clinique"], "phish", CAMP),
    mail("C004", "2026-11-20T09:15:00", "adherents@cnam-mise-a-jour.example",
         "Votre carte Labes expire bientôt",
         "Bonjour,\nVotre carte Labes arrive à expiration. Afin d'éviter toute interruption de couverture, "
         "renouvelez-la en ligne en confirmant votre identité : https://cnam-mise-a-jour.example/labes\n"
         "Service client CNAM",
         ["https://cnam-mise-a-jour.example/labes"], "phish", CAMP),
    mail("C005", "2026-11-20T09:20:00", "info@cnam-mise-a-jour.example",
         "Avis important concernant votre affiliation",
         "Bonjour,\nUne anomalie a été détectée sur votre affiliation CNAM. Merci de vous identifier "
         "aujourd'hui pour régulariser votre situation : https://cnam-mise-a-jour.example/affiliation\n"
         "Faute de réponse, votre dossier sera clôturé.",
         ["https://cnam-mise-a-jour.example/affiliation"], "phish", CAMP),
]

I = "@ibnsina-clinic.example"
normal = [
    mail("N001", "2026-11-18T08:00:00", "planning" + I, "Planning des gardes - décembre",
         "Bonjour à tous,\nVous trouverez le planning des gardes de décembre sur l'intranet : "
         "https://intranet.ibnsina-clinic.example/planning\nMerci de signaler tout échange avant vendredi.",
         ["https://intranet.ibnsina-clinic.example/planning"], "legit"),
    mail("N002", "2026-11-18T09:30:00", "pharmacie" + I, "Rupture temporaire - amoxicilline 1g",
         "Bonjour,\nL'amoxicilline 1g est en rupture jusqu'à lundi. Merci d'utiliser l'alternative indiquée par la pharmacie.",
         [], "legit"),
    mail("N003", "2026-11-18T10:00:00", "direction" + I, "Réunion de service jeudi 14h",
         "Bonjour,\nRéunion de service jeudi à 14h en salle B. Ordre du jour : accréditation et nouveaux protocoles.",
         [], "legit"),
    mail("N004", "2026-11-18T11:00:00", "informatique" + I, "Maintenance du serveur de messagerie samedi",
         "Bonjour,\nUne maintenance aura lieu samedi de 22h à minuit. La messagerie sera indisponible. "
         "Aucune action n'est requise de votre part.", [], "legit"),
    mail("N005", "2026-11-18T12:00:00", "laboratoire" + I, "Résultats d'analyses disponibles",
         "Bonjour,\nLes résultats des bilans du matin sont disponibles dans le dossier patient informatisé.",
         ["https://dpi.ibnsina-clinic.example/resultats"], "legit"),
    mail("N006", "2026-11-18T13:00:00", "rh" + I, "Bulletins de paie de novembre",
         "Bonjour,\nLes bulletins de paie de novembre sont disponibles sur le portail RH interne.",
         ["https://rh.ibnsina-clinic.example/paie"], "legit"),
    mail("N007", "2026-11-18T14:00:00", "formation" + I, "Formation hygiène des mains - inscriptions",
         "Bonjour,\nLa prochaine session de formation hygiène des mains a lieu le 3 décembre. Inscription auprès du cadre de santé.",
         [], "legit"),
    mail("N008", "2026-11-18T15:00:00", "cafeteria" + I, "Menu de la semaine",
         "Bonjour,\nLe menu de la semaine est affiché à l'entrée de la cafétéria. Couscous au poisson vendredi !",
         [], "legit"),
    mail("N009", "2026-11-19T08:30:00", "urgences" + I, "Transmission équipe de nuit",
         "Bonsoir,\nTrois patients en observation au box 4, 6 et 7. Merci de vérifier les constantes à 2h.",
         [], "legit"),
    mail("N010", "2026-11-19T09:00:00", "qualite" + I, "Audit accréditation - documents à préparer",
         "Bonjour,\nL'audit d'accréditation aura lieu le 10 décembre. Merci de mettre à jour les procédures de votre service.",
         [], "legit"),
    mail("N011", "2026-11-19T10:00:00", "radiologie" + I, "Scanner indisponible mardi matin",
         "Bonjour,\nLe scanner sera en maintenance mardi de 8h à 11h. Merci de reprogrammer les examens non urgents.",
         [], "legit"),
    mail("N012", "2026-11-19T11:00:00", "direction" + I, "Bienvenue aux nouveaux internes",
         "Bonjour à tous,\nNous accueillons cette semaine six nouveaux internes. Merci de leur réserver un bon accueil.",
         [], "legit"),
    mail("N013", "2026-11-19T12:00:00", "facturation" + I, "Dossiers de prise en charge à compléter",
         "Bonjour,\nPlusieurs dossiers de prise en charge sont incomplets. La liste est disponible sur l'intranet.",
         ["https://intranet.ibnsina-clinic.example/facturation"], "legit"),
    mail("N014", "2026-11-19T13:00:00", "securite" + I, "Exercice d'évacuation incendie",
         "Bonjour,\nUn exercice d'évacuation aura lieu mercredi à 10h. Merci de suivre les consignes des guides-files.",
         [], "legit"),
    mail("N015", "2026-11-19T14:00:00", "pediatrie" + I, "Échange de garde",
         "Salut,\nEst-ce que quelqu'un peut échanger sa garde du 12 contre celle du 19 ? Merci d'avance.",
         [], "legit"),
]

tricky = [
    mail("R001", "2026-11-19T15:00:00", "communication@cnam.example", "CNAM : nouvelle grille de remboursement 2026",
         "Bonjour,\nLa nouvelle grille de remboursement entre en vigueur le 1er janvier. Aucune action n'est requise. "
         "Détails sur https://www.cnam.example/actualites", ["https://www.cnam.example/actualites"], "legit"),
    mail("R002", "2026-11-19T16:00:00", "informatique" + I, "Rappel : changement de mot de passe trimestriel",
         "Bonjour,\nVotre mot de passe expire dans 7 jours. Changez-le depuis votre poste (Ctrl+Alt+Suppr). "
         "L'informatique ne vous demandera jamais votre mot de passe par e-mail.", [], "legit"),
    mail("R003", "2026-11-19T17:00:00", "rh" + I, "Mutuelle : mise à jour de vos ayants droit",
         "Bonjour,\nMerci de déposer les justificatifs de vos ayants droit au bureau RH avant le 15 décembre.",
         [], "legit"),
    mail("R004", "2026-11-19T18:00:00", "it-support@ibnsina-helpdesk.example", "Votre boîte mail est pleine",
         "Bonjour,\nVotre boîte de réception a atteint 98 %. Vérifiez votre compte pour éviter la perte de messages : "
         "https://ibnsina-helpdesk.example/quota", ["https://ibnsina-helpdesk.example/quota"], "phish", "CAMP-QUOTA"),
    mail("R005", "2026-11-19T19:00:00", "direction" + I, "Document confidentiel partagé avec vous",
         "Bonjour,\nLe compte rendu du conseil d'administration est disponible sur l'intranet, rubrique Direction.",
         ["https://intranet.ibnsina-clinic.example/direction"], "legit"),
]

exam = [
    mail("T001", "2026-11-26T09:00:00", "maj@cnam-adherents-tn.example", "Confirmez votre compte CNAM",
         "Bonjour, votre compte sera désactivé si vous ne confirmez pas vos informations : "
         "https://cnam-adherents-tn.example/confirm", ["https://cnam-adherents-tn.example/confirm"], "phish", CAMP, "test"),
    mail("T002", "2026-11-26T09:10:00", "planning" + I, "Planning des gardes - janvier",
         "Bonjour, le planning de janvier est en ligne sur l'intranet.",
         ["https://intranet.ibnsina-clinic.example/planning"], "legit", None, "test"),
    mail("T003", "2026-11-26T09:20:00", "service@cnam-mise-a-jour.example", "Remboursements suspendus",
         "Vos remboursements sont suspendus. Identifiez-vous avec vos identifiants de la clinique pour les débloquer : "
         "https://cnam-mise-a-jour.example/debloquer", ["https://cnam-mise-a-jour.example/debloquer"], "phish", CAMP, "test"),
    mail("T004", "2026-11-26T09:30:00", "pharmacie" + I, "Retour en stock - paracétamol injectable",
         "Bonjour, le paracétamol injectable est de nouveau disponible.", [], "legit", None, "test"),
    mail("T005", "2026-11-26T09:40:00", "noreply@cnam-labes.example", "Your CNAM Labes card needs renewal",
         "Dear member, please renew your Labes card today to avoid losing coverage: https://cnam-labes.example/renew",
         ["https://cnam-labes.example/renew"], "phish", CAMP, "test"),
    mail("T006", "2026-11-26T09:50:00", "direction" + I, "Vœux de fin d'année",
         "Chers collègues, la direction vous convie au pot de fin d'année le 20 décembre.", [], "legit", None, "test"),
    mail("T007", "2026-11-26T10:00:00", "communication@cnam.example", "CNAM : horaires des guichets pendant les fêtes",
         "Bonjour, nos guichets seront fermés le 1er janvier.", [], "legit", None, "test"),
    mail("T008", "2026-11-26T10:10:00", "securite@cnam-verif.example", "تحديث حسابك في الصندوق الوطني للتأمين على المرض",
         "مرحبا، يرجى تحديث بياناتك وكلمة المرور الخاصة بك خلال 24 ساعة: https://cnam-verif.example/update",
         ["https://cnam-verif.example/update"], "phish", CAMP, "test"),
    mail("T009", "2026-11-26T10:20:00", "informatique" + I, "Nouveau logiciel de prescription",
         "Bonjour, le nouveau module de prescription sera déployé lundi. Une formation est prévue.", [], "legit", None, "test"),
    mail("T010", "2026-11-26T10:30:00", "rh" + I, "Attestation de travail disponible",
         "Bonjour, votre attestation est disponible au bureau RH.", [], "legit", None, "test"),
    mail("T011", "2026-11-26T10:40:00", "helpdesk@ibnsina-support.example", "Session expirée - reconnectez-vous",
         "Votre session de messagerie a expiré. Reconnectez-vous ici : https://ibnsina-support.example/owa",
         ["https://ibnsina-support.example/owa"], "phish", None, "test"),
    mail("T012", "2026-11-26T10:50:00", "laboratoire" + I, "Résultats urgents - box 3",
         "Bonjour, les résultats du patient du box 3 sont disponibles dans le DPI.", [], "legit", None, "test"),
]


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    write_csv(OUT / "staff.csv", staff())
    write_csv(OUT / "patients.csv", patients())
    save_jsonl(OUT / "emails_campaign.jsonl", campaign)
    save_jsonl(OUT / "emails_normal.jsonl", normal)
    save_jsonl(OUT / "emails_tricky.jsonl", tricky)
    save_jsonl(OUT / "test" / "exam.jsonl", exam)
    print(f"practice data written to {OUT}")
