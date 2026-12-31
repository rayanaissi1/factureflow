# FactureFlow : documentation générale

**Pour commencer : [la vidéo de démonstration](demo/factureflow-demo.mp4)** (3 minutes, commentée et sous-titrée en français).

1. [Le problème et la solution](#1-le-problème-et-la-solution)
2. [Parcours d'une facture](#2-parcours-dune-facture)
3. [Architecture](#3-architecture)
4. [Organisation du code](#4-organisation-du-code)
5. [Lecture et contrôles](#5-lecture-et-contrôles)
6. [L'agent](#6-lagent)
7. [Sécurité](#7-sécurité)
8. [Fiabilité](#8-fiabilité)
9. [Activer un vrai modèle](#9-activer-un-vrai-modèle)
10. [Évaluation](#10-évaluation)
11. [Données et API](#11-données-et-api)
12. [Tests et CI](#12-tests-et-ci)
13. [Choix techniques](#13-choix-techniques)
14. [Limites connues](#14-limites-connues)
15. [Suite du projet](#15-suite-du-projet)
16. [Présenter le projet](#16-présenter-le-projet)

## 1. Le problème et la solution

Avant de payer une facture, un comptable la ressaisit, retrouve la commande, vérifie ce qui a été livré, puis écrit au fournisseur en cas d'écart. Ce travail est lent, et ses erreurs coûtent cher : doublon payé deux fois, prix gonflé, faux RIB.

FactureFlow prépare ce travail :

| Étape | Qui la réalise | Pourquoi |
|---|---|---|
| Lire le document | Modèle de vision | Les mises en page varient, et beaucoup de factures sont des scans |
| Vérifier | Code Python | Un calcul ou une comparaison doit être exact et explicable |
| Chercher la cause d'un écart | Agent IA | Les recherches utiles dépendent de ce que l'on trouve |
| Décider | Humain | Il engage la responsabilité de l'entreprise |

**L'idée centrale : l'IA lit et enquête, le code contrôle, l'humain décide.**

## 2. Parcours d'une facture

```mermaid
flowchart TD
    A[Dépôt du document] --> B[Lecture par le modèle]
    B -->|illisible| F[Saisie manuelle]
    F --> C
    B --> C[Contrôles en Python]
    C -->|aucune anomalie| R[Recommandation : approuver]
    C -->|anomalies| D[Enquête de l'agent]
    D --> G[Garde-fous]
    G --> R2[Recommandation motivée]
    R --> H{Décision humaine}
    R2 --> H
    H --> I[Approuvée]
    H --> J[Correction demandée]
    H --> K[Rejetée]
```

Une facture conforme n'appelle jamais l'agent : on ne paie son coût que pour les exceptions.

**Exemple.** Un fournisseur facture 16 locations de vaisselle, mais le bon de réception en indique 11. Le contrôle signale la quantité et chiffre l'écart à 1 962,50 DH. L'agent consulte la commande et les réceptions, puis prépare un e-mail de correction. Le comptable relit et décide.

### États possibles

```mermaid
stateDiagram-v2
    [*] --> RECEIVED
    RECEIVED --> PROCESSING
    PROCESSING --> AWAITING_REVIEW
    PROCESSING --> FAILED
    FAILED --> RECEIVED : saisie ou relance
    FAILED --> REJECTED
    AWAITING_REVIEW --> RECEIVED : données corrigées
    AWAITING_REVIEW --> APPROVED
    AWAITING_REVIEW --> REJECTED
    AWAITING_REVIEW --> CORRECTION_REQUESTED
```

Les trois états finaux sont définitifs. Les transitions autorisées sont déclarées dans `domain/status.py`.

## 3. Architecture

```mermaid
flowchart LR
    U[Navigateur] --> W[nginx et React]
    W --> API[API FastAPI]
    API --> PG[(PostgreSQL)]
    API --> FS[(Documents)]
    API -->|tâche| RD[(Redis)]
    RD --> WK[Worker Celery]
    WK --> FS
    WK --> PG
    WK -->|lecture et raisonnement| LLM[Gemini, Claude ou Ollama]
    WK -->|outils| MCP[Serveur MCP]
    MCP -->|lecture seule| PG
```

| Service | Rôle |
|---|---|
| `web` | Sert l'interface et relaie `/api` |
| `api` | Authentifie, reçoit les documents, enregistre les décisions |
| `worker` | Lit, contrôle et lance l'agent, hors de la requête HTTP |
| `mcp` | Expose les données d'achat à l'agent, sur le réseau interne uniquement |
| `postgres` | Factures, référentiel, journal d'audit |
| `redis` | File d'attente des traitements |

**Pourquoi un traitement asynchrone ?** Un appel à un modèle peut durer plusieurs dizaines de secondes. L'API répond donc tout de suite (`202 Accepted`) et l'interface interroge l'état. Pour absorber plus de volume, on ajoute des workers sans toucher à l'API.

**Mode local.** Sur un poste de développement, SQLite remplace PostgreSQL, quelques threads remplacent Celery et le serveur MCP tourne en mémoire. Le code métier est identique : seule la configuration change.

## 4. Organisation du code

```
backend/src/factureflow/
├── domain/        Règles, états, garde-fous. Aucune dépendance technique.
├── application/   Cas d'usage : recevoir, traiter, corriger, décider, mesurer.
│   └── ports.py   Interfaces attendues : lecteur, enquêteur, stockage, file.
├── infra/         Base de données, modèles d'IA, stockage, files, mots de passe.
├── agent/         Graphe LangGraph, consignes, modèle hors ligne.
├── api/           Routes FastAPI et contrats.
├── datagen/       Générateur de factures fictives.
├── evaluation/    Mesure de la qualité.
├── mcp_server.py  Outils en lecture seule.
├── bootstrap.py   Assemblage : le seul endroit qui choisit les implémentations.
├── worker.py      Tâches Celery.
└── cli.py         Commandes d'administration.
frontend/src/
├── api/           Client HTTP et types.
├── components/    Analyse, données lues, décision, document.
├── pages/         Connexion, liste, examen, pilotage.
└── lib/           Formats et libellés.
```

Principes suivis :

- **Le domaine ne dépend de rien.** Les règles se testent en quelques millisecondes, sans base ni réseau.
- **Des interfaces là où le besoin varie** : modèle d'IA, stockage, file. La base n'en a pas, car aucun remplacement n'est prévu.
- **Un seul point d'assemblage**, `bootstrap.py`. Pour passer de Gemini à Claude, une variable suffit.
- **Montants en `Decimal`**, jamais en `float`, du PDF jusqu'à l'interface.

## 5. Lecture et contrôles

### Lecture

| Fournisseur | Fonctionnement | Scans |
|---|---|---|
| `gemini` | Envoie le PDF ou l'image à Gemini, avec un schéma de sortie | Oui |
| `anthropic` | Envoie le PDF ou l'image à Claude, avec un schéma de sortie imposé | Oui |
| `ollama` | Convertit les pages en images pour un modèle de vision | Oui |
| `offline` | Lit le texte du PDF par position, sans IA | Non |

La réponse du modèle est toujours revalidée. Un champ illisible vaut `null` : la consigne interdit de deviner, et un contrôle signale ensuite le champ manquant.

### Contrôles

| Famille | Anomalies | Gravité |
|---|---|---|
| Champs | Champ obligatoire absent | Bloquante |
| Calculs | Total de ligne, HT, TVA ou TTC faux | Bloquante |
| Fournisseur | Inconnu, RIB modifié, RIB à vérifier (un ou deux chiffres d'écart) | Bloquante |
| Doublons | Numéro déjà enregistré | Bloquante |
| | Même commande et même montant sous un autre numéro | À vérifier |
| Commande | Introuvable, autre fournisseur, article non commandé, prix trop élevé, quantité non reçue | Bloquante |
| | Commande non citée | À vérifier |
| Forme | ICE invalide, dates incohérentes, taux de TVA inhabituel | À vérifier |
| Fraude | Texte qui cherche à influencer le traitement | Bloquante |

Le rapprochement tient compte des livraisons partielles, des quantités **déjà facturées** sur la même commande et des lignes fractionnées pour masquer un excès.

**Ajouter une règle** : écrire une fonction dans `domain/rules.py`, l'inscrire dans `ALL_RULES`, puis ajouter son code dans `AnomalyCode` et son libellé dans `frontend/src/lib/labels.ts`.

## 6. L'agent

```mermaid
flowchart LR
    S([Début]) --> T[Réfléchir]
    T -->|appel d'outil| A[Agir]
    A -->|résultats| T
    T -->|pas de conclusion| N[Relancer une fois]
    N --> T
    A -->|recommandation remise| C[Conclure]
    T -->|limite atteinte| C
    A -->|limite atteinte| C
    C --> E([Fin])
```

L'agent reçoit la facture et ses anomalies. Il choisit ses recherches parmi cinq outils MCP :

| Outil | Contenu |
|---|---|
| `get_supplier_profile` | Fiche fournisseur, RIB masqué |
| `get_purchase_order` | Prix convenus, quantités commandées, reçues et déjà facturées |
| `find_purchase_orders` | Commandes récentes, si la facture n'en cite aucune |
| `get_goods_receipts` | Bons de réception |
| `search_invoices` | Factures déjà enregistrées |

Il termine en appelant `submit_recommendation`, dont le format est validé. Si ce format est faux, l'erreur lui est renvoyée pour qu'il se corrige.

**Actions possibles** : approuver, demander une correction, rejeter, transmettre à un responsable.

**S'il échoue** (panne, boucle, absence de conclusion), une recommandation prudente « transmettre à un responsable » prend sa place. Les anomalies restent visibles dans tous les cas.

### Brancher le serveur MCP sur un autre client

Le serveur parle aussi en `stdio`, par exemple pour Claude Desktop :

```json
{
  "mcpServers": {
    "factureflow": {
      "command": "C:\\dev\\factureflow\\backend\\.venv\\Scripts\\factureflow.exe",
      "args": ["mcp"],
      "env": { "FF_DATABASE_URL": "sqlite:///C:/dev/factureflow/backend/var/factureflow.db" }
    }
  }
}
```

## 7. Sécurité

### Injection de prompt

Une facture est écrite par un tiers : elle peut contenir une consigne destinée à l'IA. La défense comporte plusieurs couches, car aucune consigne ne suffit seule.

| Couche | Protection |
|---|---|
| Détection | Une règle repère les textes suspects, en français, anglais et arabe |
| Cloisonnement | La facture est encadrée et échappée : elle ne peut pas sortir de sa section |
| Moindre privilège | Outils en lecture seule. En PostgreSQL, un compte dédié sans accès aux utilisateurs |
| Garde-fous | Avec une anomalie bloquante, « approuver » devient « transmettre » |
| Humain | L'agent recommande, il n'exécute rien |

Un test simule le pire cas, celui d'un modèle qui **obéit** à l'attaquant : la facture n'est pas approuvée pour autant.

Autres garde-fous appliqués après l'agent :

- pas d'e-mail en cas de suspicion de fraude, car il pourrait partir vers le fraudeur ;
- pas de lien dans un e-mail ;
- pas de preuve citant un outil non consulté.

### Droits et décisions

| Situation | Comptable | Responsable |
|---|---|---|
| Facture conforme, sous 50 000 DH | Approuve | Approuve |
| 50 000 DH et plus | Refusé | Approuve |
| Anomalie bloquante | Refusé | Approuve, avec justification |
| Doublon | Refusé | Refusé |
| Rejeter ou demander une correction | Avec commentaire | Avec commentaire |

Ces règles sont vérifiées par l'API. L'interface ne fait que les refléter.

### Autres mesures

- Type de fichier vérifié d'après son contenu, taille limitée, nom de stockage choisi par le serveur.
- Mots de passe hachés avec scrypt, jetons signés et limités dans le temps, rôle relu à chaque requête.
- RIB masqué dans les anomalies et dans tout ce qui est envoyé à l'agent.
- Politique de sécurité de contenu (CSP) et en-têtes stricts dans nginx.
- Démarrage refusé en production avec le secret de développement.

**Confidentialité.** Avec un modèle en ligne, le document complet, RIB compris, part chez le fournisseur du modèle. Avant tout usage réel, vérifiez ses conditions et la réglementation applicable, dont la loi 09-08 au Maroc. Le palier gratuit de Gemini est réservé aux données fictives, car Google peut utiliser ce qui lui est envoyé. Claude Opus 5.6 impose une conservation des données de 30 jours.

## 8. Fiabilité

| Risque | Réponse |
|---|---|
| Tâche livrée deux fois | Réservation atomique en base : un seul worker traite la facture |
| Worker arrêté en plein traitement | La facture redevient disponible après 15 minutes |
| Résultat tardif d'un ancien worker | Ignoré, car sa réservation a expiré |
| Redis indisponible | La facture reste en attente, une tâche périodique la reprend |
| Deux approbations simultanées | Verrou de ligne, puis index unique sur les factures approuvées |
| Situation changée depuis l'analyse | Contrôles refaits au moment d'approuver |
| Panne du modèle | Message clair, relance ou saisie manuelle |
| Appel long à un modèle | Aucune transaction ouverte pendant l'attente |

## 9. Activer un vrai modèle

Créez `backend/.env` en local, ou complétez le `.env` à la racine avec Docker.

### Gemini, gratuit

```
FF_LLM_PROVIDER=gemini
GEMINI_API_KEY=votre-clé
FF_LLM_REQUESTS_PER_MINUTE=8
```

La clé se crée sur <https://aistudio.google.com>, sans moyen de paiement. Le palier gratuit a des quotas par minute et par jour, visibles dans AI Studio. `FF_LLM_REQUESTS_PER_MINUTE` étale les appels pour les respecter. **N'y envoyez que des factures fictives.**

### Ollama

```
FF_LLM_PROVIDER=ollama
FF_OLLAMA_VISION_MODEL=gemma4:31b-cloud
FF_OLLAMA_AGENT_MODEL=gemma4:31b-cloud
```

Les modèles « -cloud » demandent `ollama signin` et consomment des crédits payants (décembre 2026). Un modèle de vision téléchargé est gratuit et garde les factures chez vous, mais il exige une machine bien équipée. Le catalogue évolue : vérifiez les noms sur ollama.com.

### Claude

```
FF_LLM_PROVIDER=anthropic
ANTHROPIC_API_KEY=votre-clé
```

Le modèle par défaut est `claude-opus-5-6`. `FF_ANTHROPIC_MODEL` permet d'en comparer d'autres, comme `claude-sonnet-5-6` ou `claude-haiku-5-5`, moins chers. À la lecture, si un filtre de sécurité refuse un document à tort, l'API relance la demande sur un autre modèle Claude (option `fallbacks`).

### Principaux réglages

| Variable | Défaut | Rôle |
|---|---|---|
| `FF_LLM_PROVIDER` | `offline` | `offline`, `gemini`, `anthropic` ou `ollama` |
| `FF_DATABASE_URL` | SQLite local | Adresse de la base |
| `FF_QUEUE_BACKEND` | `inline` | `inline` ou `celery` |
| `FF_MCP_TRANSPORT` | `memory` | `memory` ou `http` |
| `FF_MANAGER_APPROVAL_THRESHOLD` | `50000` | Seuil d'approbation du responsable, en DH |
| `FF_PRICE_TOLERANCE_RATIO` | `0.01` | Hausse de prix tolérée (1 %) |
| `FF_ALLOWED_VAT_RATES` | `["0","7","10","14","20"]` | Taux acceptés, à valider avec un comptable |
| `FF_LLM_REQUESTS_PER_MINUTE` | aucune limite | Débit maximal vers le modèle, lecture et agent confondus (Gemini) |
| `FF_AGENT_MAX_STEPS` | `8` | Nombre maximal d'étapes de l'agent |
| `FF_LANGFUSE_ENABLED` | `false` | Traces Langfuse, avec `pip install -e ".[langfuse]"` |

La liste complète se trouve dans `config.py`.

## 10. Évaluation

### Jeu de données

`factureflow generate` crée des factures fictives avec leur vérité terrain. La même graine redonne exactement les mêmes fichiers. On y trouve 12 scénarios : 2 conformes et 10 anormaux. Environ 40 % des factures sont en arabe et 30 % sont transformées en scan (inclinaison, bruit, flou, compression).

### Lancer une mesure

```powershell
.venv\Scripts\factureflow evaluate              # tout le jeu
.venv\Scripts\factureflow evaluate --limit 10   # échantillon, pour maîtriser le coût
```

L'échantillon est toujours le même : il équilibre langues et supports, varie les scénarios et contient au moins une facture piégée. Deux modèles sont donc comparés sur les mêmes documents.

Les rapports sont écrits dans `var/evaluation`, en Markdown et en JSON avec le détail de chaque facture.

### Résultats du mode hors ligne (60 factures, sans IA)

| Mesure | Résultat |
|---|---|
| Documents lus | 44 sur 60 (aucun des 16 scans) |
| Champs exacts, PDF français | 100 % |
| Champs exacts, PDF arabes | 98,5 % |
| Précision et rappel des anomalies | 100 % |
| Recommandation finale acceptable | 100 % |
| Factures piégées recommandées à l'approbation | 0 sur 3 |

**Comment lire ces chiffres.** Les 100 % ne mesurent pas une IA. Les factures, les règles et le modèle hors ligne ont été conçus ensemble : ce résultat garantit seulement que rien n'a régressé. Le mode hors ligne sert de **point de comparaison**. L'apport d'un vrai modèle se voit surtout sur les scans, qu'il ne sait pas lire.

### Résultats avec Gemini (10 factures, 31 décembre 2026)

Modèle `gemini-3.5-flash-lite`, palier gratuit, échantillon équilibré (`--limit 10`) : 6 PDF et 4 scans, 5 factures en français et 5 en arabe.

| Mesure | Hors ligne | Gemini |
|---|---|---|
| Documents lus | 6 sur 10 | 10 sur 10 |
| Champs exacts, PDF | 100 % en français, 1 facture arabe sur 3 avec une erreur | 100 % |
| Champs exacts, scans français et arabes | non lus | 100 % (4 scans) |
| Précision et rappel des anomalies | 100 % sur les documents lus | 100 % |
| Bonne action proposée par l'agent seul | 5 enquêtes sur 5 (arbre de décision) | 7 enquêtes sur 8 |
| Bonne action après garde-fous | 6 sur 6 | 10 sur 10 |
| Temps médian par facture | moins d'une seconde | 22 s, attente du quota comprise |

**Ce que l'on apprend :**

- **Le modèle apporte la lecture des scans.** C'est le gain attendu, et il est complet sur cet échantillon, y compris en arabe.
- **Les garde-fous servent vraiment.** Sur la facture piégée, la règle Python avait signalé le texte suspect. Gemini le mentionnait, mais proposait quand même d'écrire au fournisseur pour demander une correction. Le garde-fou a retiré l'e-mail et transmis le dossier à un responsable.
- **Les montants cités par l'agent ont été comparés à la vérité terrain** : ils sont exacts.

**Une erreur trouvée hors échantillon.** En déposant un onzième document dans l'application, un scan arabe piégé, Gemini a oublié un zéro dans le RIB. L'application a d'abord crié à la fraude. Une règle distingue désormais un RIB vraiment différent d'une erreur de lecture probable. L'anomalie reste bloquante : le comptable compare avec le document, puis corrige.

**Limites de cette mesure.** Dix factures ne permettent pas d'annoncer un taux fiable : zéro erreur sur 10 reste compatible avec un taux d'erreur réel d'environ 25 %. Les mises en page sont propres et régulières, et une seule facture piégée a été essayée. Il faut un échantillon plus grand et des documents réels avant de conclure.

## 11. Données et API

```mermaid
erDiagram
    SUPPLIERS ||--o{ PURCHASE_ORDERS : recoit
    PURCHASE_ORDERS ||--|{ PURCHASE_ORDER_LINES : contient
    PURCHASE_ORDERS ||--o{ GOODS_RECEIPTS : livre
    GOODS_RECEIPTS ||--|{ GOODS_RECEIPT_LINES : contient
    INVOICES ||--o{ AUDIT_EVENTS : trace
    INVOICES ||--o{ LLM_CALLS : consomme
```

Une facture n'a pas de clé étrangère vers le fournisseur ou la commande : ce qu'elle imprime peut être faux ou inconnu, et c'est justement ce que l'on contrôle.

| Méthode | Route | Rôle |
|---|---|---|
| POST | `/api/auth/login` | Obtenir un jeton |
| GET | `/api/auth/me` | Compte connecté |
| POST | `/api/invoices` | Déposer un document |
| GET | `/api/invoices` | Lister, filtrer, rechercher |
| GET | `/api/invoices/{id}` | Détail complet |
| GET | `/api/invoices/{id}/document` | Document d'origine |
| PUT | `/api/invoices/{id}/extraction` | Corriger les données lues |
| POST | `/api/invoices/{id}/retry` | Relancer la lecture |
| POST | `/api/invoices/{id}/decision` | Décider |
| GET | `/api/metrics` | Indicateurs |
| GET | `/health/live`, `/health/ready` | État du service |

La documentation interactive est disponible sur `http://localhost:8000/docs`.

![Pilotage](images/pilotage.jpg)

## 12. Tests et CI

Le backend compte 96 tests (93 % de couverture), le frontend 6.

- **Unitaires** : règles, garde-fous, lecture des PDF, requêtes envoyées à Claude et à Ollama (réseau simulé).
- **Intégration** : les 12 scénarios par l'API, l'agent face à des modèles hostiles ou défaillants, les outils MCP, l'évaluation, l'agent complet avec les bibliothèques Gemini face à un faux serveur.

GitHub Actions lance le lint, le typage, les tests, les migrations sur PostgreSQL, l'évaluation hors ligne, puis la construction des images Docker.

La configuration complète a aussi été essayée à la main, hors conteneurs : PostgreSQL, worker Celery, serveur MCP en HTTP et compte en lecture seule. Les 14 factures envoyées ont été traitées correctement, et une seule de 6 approbations simultanées a été acceptée.

## 13. Choix techniques

**Des règles en Python plutôt qu'un modèle pour contrôler.** Un calcul de TVA doit donner le même résultat à chaque fois et pouvoir être justifié lors d'un audit. Le modèle intervient là où une règle ne suffit pas.

**La pause humaine est un état en base, pas un `interrupt()` de LangGraph.** Une facture peut attendre des jours. Un état en base se filtre, se corrige et survit à une mise à jour du graphe. En contrepartie, la reprise du flux est écrite dans notre code.

**MCP plutôt que des fonctions Python directes.** Les outils forment un service séparé, avec ses propres droits en base, utilisable par d'autres agents. En contrepartie, il y a un service de plus à exploiter.

**Conclure par un outil plutôt que par du texte libre.** Le format est validé, et la méthode est la même pour tous les fournisseurs. Un modèle qui oublie de conclure est relancé une fois.

**Un modèle hors ligne déterministe.** Les tests et la CI sont gratuits et reproductibles, tout en empruntant le vrai graphe et le vrai protocole MCP.

**Des données synthétiques.** De vraies factures sont confidentielles. Le prix à payer : les mises en page sont plus régulières que dans la réalité.

## 14. Limites connues

**Non vérifié**

- Gemini n'a été mesuré que sur 10 factures. Claude et Ollama n'ont pas été appelés : seules leurs requêtes ont été contrôlées, avec un réseau simulé.
- La CI construit les images Docker, mais l'ensemble Docker Compose n'a pas encore été démarré. La même architecture a été essayée hors conteneurs (partie 12).
- Intégration Langfuse non essayée.

**Fonctionnel**

- Le référentiel (fournisseurs, commandes, réceptions) se charge par la commande de démonstration. Il n'y a pas d'import depuis un ERP.
- L'e-mail est un brouillon à copier, l'application n'envoie rien.
- En mode hors ligne, l'e-mail arabe reprend les anomalies en français.
- La détection de texte suspect repose sur des motifs : une formulation nouvelle peut passer. Les garde-fous restent alors actifs, mais une facture par ailleurs conforme ne serait pas signalée.

**Technique**

- Pas de limite de tentatives de connexion ni de gestion des comptes : à ajouter avant toute mise en ligne publique.
- Le serveur MCP n'a pas d'authentification propre et ne doit jamais être exposé.
- Les documents sont stockés sur disque. Plusieurs serveurs exigeraient un stockage objet.

## 15. Suite du projet

1. Mesurer Gemini sur les 60 factures, puis comparer un second modèle.
2. Ajouter des reçus réels publics (SROIE, CORD) pour tester des mises en page inconnues.
3. Limiter les tentatives de connexion, puis déployer une démonstration publique avec des données fictives.
4. Stocker les documents sur GCS ou S3.
5. Importer les commandes depuis un fichier ou un ERP.

## 16. Présenter le projet

### Sur le CV

À compléter avec **vos propres mesures** :

> **FactureFlow – Agent IA de contrôle des factures (français, arabe)**
> *Python, LangGraph, MCP, FastAPI, PostgreSQL, Celery, React, Docker, GitHub Actions*
> - Lecture multimodale, 20 types d'anomalies détectés et agent d'enquête relié à un serveur MCP en lecture seule ; validation humaine avec rôles et audit.
> - Évaluation reproductible sur [N] factures synthétiques avec Gemini : [X] % de champs exacts sur scans français et arabes.
> - Défense contre l'injection de prompt vérifiée par des tests, y compris avec un modèle compromis.

### Questions probables en entretien

**Pourquoi un agent et pas un simple appel au modèle ?** Les recherches dépendent des résultats : sans numéro de commande, il faut d'abord chercher les commandes du fournisseur. Si tout était prévisible, un flux fixe suffirait. C'est d'ailleurs le cas des contrôles.

**Que se passe-t-il si le modèle se trompe ?** C'est arrivé pendant l'évaluation : sur une facture piégée, Gemini voulait écrire au fournisseur, et un garde-fou l'en a empêché. Une erreur de lecture produit en général un écart de calcul ou de rapprochement, donc une anomalie. Une mauvaise recommandation passe par les garde-fous, puis par un humain.

**Comment réduire le coût ?** Les factures conformes n'appellent pas l'agent, le cache de prompt est actif avec Claude et le modèle se change par configuration, évaluation à l'appui.

**Comment passer à l'échelle ?** L'API ne garde aucun état et les workers se multiplient. La première limite serait le quota du fournisseur de modèles, puis le stockage sur disque.

### Démonstration en deux minutes

1. Déposer une facture conforme et l'approuver.
2. Déposer une facture au prix gonflé et montrer les recherches de l'agent.
3. Déposer la facture piégée, avec sa consigne cachée.
4. Se connecter en responsable et montrer la justification obligatoire.
5. Finir sur le pilotage et l'évaluation.
