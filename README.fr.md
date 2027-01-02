# Apnea Deck

[English](README.md) · **Français**

Un compagnon de bord de bassin pour les encadrants d'apnée : préparez une séance en piscine, suivez-la sur votre téléphone au bord de l'eau, et gardez une trace de ce qui a vraiment été fait.

> Disponible en français et en anglais. La langue suit celle du navigateur et se change dans les réglages.

## Démo

**[Essayer la démo](https://davidszerman.github.io/apnea-deck/)**, en anglais, avec des séances fictives. Tout reste dans votre navigateur, et vos changements sont effacés chaque jour à 1 h du matin, heure de Paris. N'y saisissez ni nom ni information de santé.

Elle fonctionne sans serveur : elle ne montre donc pas les comptes, les séances publiques, les versions précédentes ni l'affichage pour les élèves sur un autre écran.

## Captures d'écran

Prises en anglais, avec les séances fictives de la démo.

| Accueil | Une séance | Apnée | Récupération |
|---|---|---|---|
| <img src="docs/screenshots/home.png" width="200" alt="Accueil : la séance du jour dans un cadre, les suivantes, et trois onglets en bas"> | <img src="docs/screenshots/session.png" width="200" alt="Page d'une séance : modifier, imprimer et d'autres actions, le créneau, chaque exercice avec son heure de début, et le bouton de démarrage toujours visible en bas"> | <img src="docs/screenshots/breath-hold.png" width="200" alt="Bord de bassin : chrono bleu pendant une apnée, avec la consigne de sécurité en rouge au-dessus"> | <img src="docs/screenshots/recovery.png" width="200" alt="Bord de bassin : chrono vert pendant une récupération, avec l'annonce de l'apnée suivante"> |

Sur un ordinateur, la liste reste à côté de la séance ouverte :

<img src="docs/screenshots/computer.png" width="840" alt="Fenêtre large : menu à gauche, liste des séances, et séance ouverte avec ses horaires et le bouton de démarrage">

La page programme de la fiche imprimée, suivie de la page sécurité :

<img src="docs/screenshots/printed-sheet.png" width="840" alt="Fiche imprimée en paysage : un tableau des exercices avec les conseils de sécurité, les horaires et les durées">

## Fonctions

- **Préparation des séances** : séance statique ou dynamique, heures de début et de fin, horaires de chaque phase calculés automatiquement, nom de l'encadrant. Sur la page de la séance, touchez un exercice pour lire ses consignes et son chrono.
- **Calendrier et historique** : donnez une date à une séance, si vous le souhaitez, et voyez ce qui est à venir et ce qui a été fait. Une séance terminée est marquée comme faite.
- **Bord de bassin** : grand affichage, phase en cours, avance ou retard sur l'horaire. Chaque étape peut être passée.
- **Affichage pour les élèves** : l'exercice, ses consignes de sécurité et le chrono en très gros, sur le même appareil ou sur une tablette qui scanne un QR code. Il ne commande rien, et retire le chrono quand la liaison avec le téléphone est perdue ou qu'un incident est signalé.
- **Rattraper un retard** : à partir de 5 minutes de retard, l'application propose quoi raccourcir ou passer, et un appui peut être annulé. Les échauffements, les récupérations, les introductions, les conclusions et les séries d'un chrono ne sont jamais touchés.
- **Chronos** : départs fixes, distances en dynamique, récupérations en temps ou en respirations comptées, séries avec leur propre durée et leur propre récupération pour chaque apnée, binômes en alternance, chrono libre et pauses.
- **Table statique** : remplissez une série à partir d'une apnée et d'une récupération qui diminue, en temps ou en respirations. Ses consignes de sécurité sont ajoutées et peuvent être changées. Une récupération très courte doit être confirmée : ce seuil est un choix de l'application, pas une règle fédérale.
- **Durée estimée** : en statique, les apnées et les récupérations ; en dynamique, d'après les distances, le nombre de participants et de lignes d'eau, le temps moyen au 25 m et la règle de départ. Pour la préparation seulement, jamais un signal de départ.
- **Mise en place** : ajoutée à la durée de chaque exercice, 2 minutes par défaut, et comptée dans le total, les horaires et la fiche imprimée. Les introductions, les conclusions et les récupérations n'en ont pas, et chaque exercice peut avoir sa propre valeur. La page de la séance passe en jaune quand il reste moins de 10 minutes sur le créneau, et en rouge quand les exercices n'y tiennent pas.
- **Bips et préparation** : en dynamique, un rappel dit que le bip ne concerne que le premier nageur de chaque série. Chaque exercice peut laisser un temps pour se préparer avant le premier départ.
- **Lisible dans l'eau** : bleu pour une apnée, vert pour une récupération, cadre jaune pour les 10 dernières secondes. La couleur reste neutre quand le chrono décompte jusqu'au départ suivant. Sans chrono, le temps restant de l'étape s'affiche en gros.
- **Bip d'avance** : trois bips courts terminent chaque décompte. Chaque séance peut en ajouter un 5 ou 10 secondes avant la fin.
- **Annonces vocales** : désactivées par défaut, réglées séance par séance. Une voix du téléphone annonce les départs, le temps restant et la dernière série, en plus des bips. Elle ne remplace pas la surveillance.
- **Un chrono qui résiste** : il continue quand le programme est ouvert, et revient en pause, au même endroit, si la page se recharge.
- **Cycles d'entraînement** : regroupez des séances autour d'un but, et voyez combien sont faites et laquelle est la suivante. Une séance montre son cycle et sa place dans celui-ci, sur sa page et sur la fiche imprimée.
- **Cycles modèles** : partez d'un cycle entier, puis adaptez-le. Deux cycles de six séances sont fournis, « Relaxation et statique » et « Technique et dynamique » : des propositions à vérifier par l'encadrant, sans performance maximale, et non un programme fédéral. Tout cycle peut être enregistré comme modèle, sans ses dates, son groupe ni ses bilans.
- **Séance proposée** : choisissez l'horaire et un thème (technique, hypercapnie, relaxation ou mixte), et l'application compose une séance à partir des exercices enregistrés, hors ligne et sans IA. Elle contient toujours l'introduction, un échauffement et la conclusion, ne dépasse jamais le créneau et n'utilise jamais une épreuve d'examen. L'application ne connaît pas le groupe : l'encadrant la relit et l'adapte.
- **Modèles** : partez d'une séance ou d'un exercice fournis, ou créez les vôtres, dans la bibliothèque ou depuis une séance ouverte. Tout exercice d'une séance peut être copié dans les exercices enregistrés. Avec les comptes, les administrateurs et les gestionnaires peuvent partager des modèles et des exercices avec tout le monde, et changer ou supprimer ceux qui sont communs.
- **Objectifs par niveau** : rappelez ce que le niveau encadré doit atteindre (distance, séries, statique, profondeur) en haut d'une séance, et ceux du type de séance sur la fiche imprimée. Les valeurs de la fédération française (FFESSM) sont fournies ; avec les comptes, un administrateur ou un gestionnaire peut les changer et ajouter des niveaux. Le texte sous les objectifs, qui contient un message de sécurité, peut être changé ou vidé dans chaque séance ; un administrateur ou un gestionnaire règle celui par défaut, en français et en anglais. La page sécurité de la fiche imprimée garde toujours son propre message.
- **Bibliothèque d'exercices** : enregistrez vos exercices habituels, indiquez s'ils sont statiques, dynamiques ou les deux, et réutilisez-les dans toute séance. Les épreuves en piscine des examens FFESSM, AIDA, PADI, CMAS et Molchanovs sont fournies, regroupées par fédération. Le document officiel en vigueur fait foi, et Apnea Deck n'est affilié à aucune d'elles. Les consignes et les consignes de sécurité ont des champs séparés.
- **Favoris et récents** : une étoile garde un exercice en haut de la bibliothèque, suivi des cinq derniers choisis. Avec les comptes, ils suivent la personne et nul autre ne les voit.
- **Nombre d'utilisations** : combien de fois chaque exercice et chaque modèle a été choisi, avec un tri, pour aider à en choisir un ou à trouver ce qui peut être supprimé. Le compte commence à l'installation de cette version.
- **Bilan facultatif** : notez ce qui a été fait, passé, modifié ou remplacé. L'heure et l'exercice d'un incident signalé y sont déjà, et peuvent être retirés.
- **Reprise** : dans un cycle, la séance suivante du même type propose ce qui a été passé, modifié ou remplacé la dernière fois.
- **Bilan de saison** : les séances faites de septembre à août, avec le temps et la dernière date de chaque type d'exercice. Les saisons passées restent consultables.
- **Agenda** : ajoutez une séance ou un cycle à Google Agenda, ou téléchargez un fichier pour un autre agenda.
- **Impression et export** : PDF ou Word, pour emporter une version papier à la piscine. Les fichiers sont en paysage, nommés avec la date et le titre, et créés sur le téléphone, même hors ligne. Les exercices tiennent sur une page quand c'est possible, suivis d'une page sécurité avec de la place pour des notes.
- **Page sécurité** : ses textes peuvent être changés pour chaque séance : exigences, conseils et notes. Deux lignes sont toujours imprimées : jamais d'hyperventilation ni d'apnée sans surveillance, et l'alerte des secours. Avec les comptes, un administrateur ou un gestionnaire règle les textes par défaut en français et en anglais, après avoir comparé les anciens et les nouveaux.
- **Dupliquer** une séance existante pour préparer la suivante.
- **Comptes facultatifs** : donnez à chaque encadrant des séances, des bilans et des exercices privés, protégés par un mot de passe.
- **Connexion OIDC facultative** : avec les comptes, utilisez un fournisseur d'identité comme Authentik en plus des mots de passe.
- **Séances publiques** : avec les comptes, partagez une séance avec tout le monde. Seul son créateur peut la modifier, et les autres comptes peuvent la dupliquer.
- **Connecteur Claude facultatif** : avec les comptes, demandez à Claude une séance ou un cycle entier et retrouvez-le dans l'application. Rien de ce qu'il prépare ne peut être démarré, imprimé ou partagé avant qu'un encadrant l'ait relu. Désactivé par défaut.
- **Séances partagées** : avec les comptes, préparez et menez une séance privée avec les encadrants de votre choix, en lecture ou en modification. Chacun garde son propre bilan. Deux personnes qui la changent en même temps ne perdent rien.
- **Journal des changements** : avec les comptes, les administrateurs et les gestionnaires voient qui a changé les contenus communs, avec le texte avant et après, et les consignes de sécurité en premier.
- **QR code et lien** : ouvrez une séance publique sur un autre téléphone, sans compte.
- **Versions précédentes** : reprenez une version antérieure d'une séance, d'un modèle, d'un exercice enregistré, d'un bilan ou d'un cycle, ou un élément supprimé.
- **Export et import** : toutes vos données dans un seul fichier. Un import n'écrase jamais rien.
- **Deux présentations** : trois onglets en bas (séances, bibliothèque, réglages), ou un mode débutant qui masque les cycles et la bibliothèque. Le choix se fait sur chaque téléphone, même sans compte. Rien n'est supprimé quand la présentation change.
- **Ordinateur et grande tablette** : à partir de 1 000 pixels de large, la liste reste à côté de la séance, de l'exercice ou du modèle ouverts, et la page de modification a deux colonnes.
- **Bouton Retour** : celui du téléphone revient à la page précédente. Pendant une séance, il ne quitte jamais le chrono.
- **Affichage sombre** : très contrasté, pour les piscines peu éclairées. Par défaut il suit le téléphone, clair ou sombre. « Clair » ou « Sombre » peut être choisi sur chaque téléphone.
- **Taille du texte** : normale, grande ou très grande, choisie sur chaque téléphone. La séance en cours et la fiche imprimée ne changent pas.
- **Fonctionne hors ligne** : les séances sont gardées sur le téléphone et synchronisées avec votre serveur au retour du réseau.
- **Message de nouvelle version** : une page ouverte propose de se recharger après une mise à jour du serveur, jamais pendant une séance.

## Sécurité

Apnea Deck est un outil d'organisation. Il ne surveille pas les apnéistes et ne remplace ni un encadrant qualifié, ni une surveillance directe, ni un plan de secours.

- Ne pratiquez jamais l'apnée dans l'eau sans surveillance directe.
- Ne faites jamais d'hyperventilation avant une apnée.
- L'encadrant reste responsable de l'adaptation de chaque séance au groupe.

## Fonctionnement

- Une seule page web, à installer sur l'écran d'accueil du téléphone avec « Installer l'application », dans les réglages.
- Un petit serveur écrit en Python avec la seule bibliothèque standard, et une base de données SQLite.
- Hébergé chez vous avec Docker. Aucun service tiers, aucun pistage, à deux exceptions près. Le bouton « Google Agenda », quand on le touche, envoie à Google le titre, l'horaire et le programme de la séance. Le [connecteur Claude](#connecteur-claude), désactivé par défaut, laisse Claude lire le contenu d'un compte dont le propriétaire l'a autorisé.

**Il n'y a pas de connexion par défaut.** Toute personne qui peut atteindre l'adresse peut lire et modifier les séances. Si ce n'est pas ce que vous voulez, activez les [comptes](#comptes) ou placez l'application derrière un proxy inverse avec authentification.

L'affichage pour les élèves sur un autre écran passe par votre serveur. Le téléphone envoie l'étape en cours toutes les 2 secondes : l'exercice, ses consignes de sécurité et le chrono, jamais le titre, les noms, le groupe ni les notes. Elle n'est gardée qu'en mémoire, et effacée à la fin de la séance ou après 10 minutes sans nouvelles. Le lien contient un code aléatoire : qui le possède peut regarder, mais ne peut rien changer.

Quand la même séance est modifiée sur deux appareils, la dernière version envoyée l'emporte. Le serveur garde les 20 versions précédentes, et l'application peut les reprendre. Une version est enregistrée à chaque pause dans les changements. Un élément supprimé peut aussi être récupéré : par son propriétaire avec les comptes, par toute personne qui peut atteindre l'adresse sans eux. Une séance [partagée avec un autre compte](#comptes) suit une autre règle : rien n'est remplacé sans prévenir la personne.

## Installation

Il vous faut Docker avec le plugin Compose. Ces instructions fonctionnent une fois la première version publiée.

1. Créez un dossier avec son répertoire de données, qui appartient à l'utilisateur sous lequel tourne l'application :

   ```sh
   mkdir -p apnea-deck/data && cd apnea-deck
   sudo chown 1000:1000 data
   ```

2. Téléchargez [`compose.yaml`](compose.yaml) dans ce dossier.
3. Démarrez avec `docker compose up -d`, puis ouvrez <http://localhost:8000>.

Pour l'utiliser sur un téléphone, publiez-la derrière un proxy inverse en HTTPS : les navigateurs n'autorisent l'usage hors ligne qu'en HTTPS. Touchez ensuite « Installer l'application » dans les réglages. Sur un iPhone, l'application montre les étapes à suivre dans Safari.

Tout est enregistré dans `data/apnea-deck.db`. Incluez ce dossier dans vos sauvegardes.

Ne copiez pas seulement `apnea-deck.db` pendant que l'application tourne : les derniers changements peuvent être encore dans le fichier `apnea-deck.db-wal`, à côté, et seraient perdus. Utilisez un outil de sauvegarde qui connaît SQLite, comme la commande `.backup` de `sqlite3`, ou arrêtez l'application pendant la copie :

```sh
docker compose stop apnea-deck && cp -a data data-backup-$(date +%F-%H%M) ; docker compose start apnea-deck
```

## Configuration

Tous les réglages du serveur sont facultatifs. [`.env.example`](.env.example) les liste tous avec des valeurs d'exemple :

1. Téléchargez-le à côté de `compose.yaml`, copiez-le avec `cp .env.example .env`, puis protégez la copie avec `chmod 600 .env`.
2. Dans `.env`, retirez le `# ` devant les réglages dont vous avez besoin et mettez vos propres valeurs.
3. Dans `compose.yaml`, décommentez `env_file: .env`, puis lancez `docker compose up -d`.

Les réglages placés sous `environment:` dans `compose.yaml` fonctionnent toujours, et l'emportent sur les mêmes dans `.env`. Ne publiez jamais `.env` : il contient des mots de passe.

| Variable | Par défaut | Rôle |
|---|---|---|
| `APNEA_DECK_PORT` | `8000` | Port dans le conteneur |
| `APNEA_DECK_DATA` | `/data` | Dossier de la base de données |
| `APNEA_DECK_FRAME_ANCESTORS` | vide | Origines autorisées à intégrer l'application, séparées par des espaces |
| `APNEA_DECK_ACCOUNTS` | désactivé | `1` active les comptes |
| `APNEA_DECK_REGISTRATION` | `approval` | Qui peut créer un compte : `open`, `approval` ou `closed` |
| `APNEA_DECK_SMTP_HOST` | vide | Serveur de messagerie pour les e-mails des comptes, voir [plus bas](#e-mails-des-comptes) |
| `APNEA_DECK_OIDC_ISSUER` | vide | Fournisseur d'identité, voir [plus bas](#connexion-avec-oidc) |
| `APNEA_DECK_CLAUDE` | désactivé | `1` permet à chacun de relier Claude à son compte, voir [plus bas](#connecteur-claude) |

## Comptes

Les comptes sont désactivés par défaut. Quand ils sont activés, chaque compte a ses propres séances, cycles, bilans, modèles et exercices enregistrés. Un compte, c'est un identifiant et un mot de passe. L'adresse e-mail n'est proposée que si les [e-mails des comptes](#e-mails-des-comptes) sont configurés, et elle est facultative. À l'inscription, le mot de passe et l'adresse se saisissent deux fois, pour éviter les fautes de frappe. Chacun peut aussi ajouter son prénom et son nom, que seuls lui et les administrateurs voient. La personne qui gère le serveur peut toujours lire la base de données.

1. Sauvegardez le dossier `data`.
2. Réglez ces deux variables dans [`.env`](#configuration), ou ajoutez ceci au service dans `compose.yaml`, puis lancez `docker compose up -d` :

   ```yaml
       environment:
         APNEA_DECK_ACCOUNTS: "1"
         APNEA_DECK_REGISTRATION: approval
   ```

3. Créez l'administrateur, en remplaçant `your-name` par son identifiant. Personne ne peut s'inscrire avant :

   ```sh
   docker exec apnea-deck python /app/server.py admin your-name
   ```

4. La commande affiche une fin d'adresse comme `/#code=…`. Ajoutez-la à l'adresse de l'application, ouvrez-la et choisissez votre mot de passe. Tout ce qui était déjà enregistré appartient maintenant à ce compte.

| `APNEA_DECK_REGISTRATION` | Qui peut créer un compte |
|---|---|
| `approval` (par défaut) | Tout le monde, mais l'administrateur doit activer le compte avant qu'il puisse servir |
| `open` | Toute personne qui peut atteindre l'adresse |
| `closed` | L'administrateur seulement, qui envoie à la personne un lien pour choisir un mot de passe |

- **Séances publiques** : les séances sont privées tant que leur créateur ne les rend pas publiques ou ne les partage pas avec des comptes de son choix. Toute personne qui peut atteindre l'adresse peut alors voir, mener et imprimer les séances publiques, et voit l'identifiant, le nom de l'encadrant, le texte sous les objectifs et les textes de la page sécurité. Les bilans et les dates des séances ne sont jamais publics. Un administrateur ou un gestionnaire peut masquer la séance publique de quelqu'un d'autre, sans la changer ni la supprimer.
- **Séances partagées** : « Partager avec un encadrant », sous « ⋯ » d'une séance, invite un autre compte par son identifiant exact, ou par son adresse e-mail confirmée quand les [e-mails des comptes](#e-mails-des-comptes) sont configurés. Il n'y a pas de liste des comptes. L'autre personne accepte ou refuse dans l'application, et ne reçoit la séance que si elle accepte. « Lecture » lui permet de la lire, la mener, l'imprimer et la dupliquer ; « Modification » lui permet aussi de la changer, ainsi que sa date et son groupe. Seul le créateur peut la rendre publique, la partager, la supprimer, la mettre dans un cycle ou reprendre une version précédente. Les bilans, le cycle et l'état « faite » ne sont jamais envoyés. Au plus 10 personnes par séance.
- **Deux personnes sur une séance partagée** : une personne en « Modification » enregistre avec du réseau, et compare les deux versions si la séance a changé depuis qu'elle l'a ouverte. Le créateur peut toujours la changer hors ligne : si l'autre personne l'a changée entre-temps, la version du créateur devient une copie privée séparée, et l'application le dit. Le retrait d'un accès prend effet à la prochaine connexion de l'autre téléphone. Supprimer la séance met fin au partage, et une séance récupérée est privée.
- **Trouver un compte** : une invitation dit si un compte existe pour un identifiant ou une adresse confirmée : une personne connectée peut donc vérifier une adresse qu'elle connaît déjà. Chaque compte a 20 essais par jour, et l'adresse n'est jamais montrée à personne. Une adresse non confirmée et un compte désactivé donnent la même réponse qu'un compte inconnu.
- **Modèles** : les séances modèles, les cycles modèles et les exercices enregistrés sont propres à chaque compte. Un administrateur ou un gestionnaire peut ajouter les siens aux communs (« Mettre dans les communs »), pour tout le monde, y compris les personnes sans compte. Ce qui est commun n'appartient à aucun compte : tous les administrateurs et gestionnaires peuvent le changer, le masquer, le supprimer et le récupérer, et il reste quand la personne qui l'a ajouté s'en va. Si deux personnes le changent en même temps, la seconde est prévenue et rien n'est écrasé. « Retirer des communs » le place dans « Les miens » de la personne qui le retire. Ils peuvent aussi changer les exercices et les séances modèles fournis en français et en anglais (d'abord la langue de l'application, l'autre à la demande, et aucune n'est obligatoire), les supprimer pour tout le monde et les récupérer. Leurs changements sont gardés quand l'application est mise à jour : si le texte fourni a changé aussi, l'application montre les deux. Un exercice d'une séance publique peut être copié par toute personne qui a un compte. Le nom de l'encadrant n'est pas inclus.
- **Nombre d'utilisations** : le serveur garde, pour chaque exercice et chaque modèle, un total et la date de la dernière utilisation. Un total inférieur à 5 sur un contenu commun s'affiche « Utilisé moins de 5 fois », pour que personne ne devine qui l'a utilisé. Les administrateurs et les gestionnaires voient le nombre exact et le mois de la dernière utilisation, jamais par qui ni dans quelle séance. Les séances des personnes sans compte restent sur leur téléphone et ne sont pas comptées.
- **Mot de passe oublié** : l'administrateur crée un lien dans « Gérer les comptes », dans les réglages, sous « Administration ». Il fonctionne une fois, pendant 24 heures. Avec les [e-mails des comptes](#e-mails-des-comptes), chacun peut aussi recevoir un lien lui-même. Un administrateur relance la commande de l'étape 3 pour son propre compte, ce qui le réactive aussi si un autre administrateur l'a désactivé.
- **Retirer un accès** : un appareil reste connecté 180 jours, renouvelés à l'usage. « Désactiver », dans « Gérer les comptes », déconnecte le compte de tous ses appareils. Rien n'est effacé. Ses séances publiques sont masquées jusqu'à ce que « Réactiver » rétablisse l'accès ; les copies faites par d'autres personnes restent.
- **Plusieurs administrateurs** : « Nommer administrateur », dans « Gérer les comptes », demande votre mot de passe et donne à l'autre personne les mêmes droits que les vôtres, y compris sur les comptes. Elle doit s'être connectée une fois, avec un mot de passe ou le fournisseur d'identité. Les administrateurs peuvent se retirer leurs droits entre eux, mais jamais les leurs : il en reste donc toujours un. Ce qu'une personne a partagé avec tout le monde reste partagé.
- **Gestionnaires** : « Nommer gestionnaire », dans « Gérer les comptes », permet à quelqu'un de s'occuper des exercices et des séances modèles communs, des objectifs par niveau, des textes de la page sécurité et des séances publiques, sans donner accès aux comptes : il ne voit ni liste des comptes, ni nom, ni adresse, seulement les identifiants dans le journal des changements, et ne peut nommer personne. Une confirmation est demandée, pas votre mot de passe. Un gestionnaire peut changer les consignes de sécurité : choisissez quelqu'un à qui vous les confiez sans réserve. « Retirer le rôle de gestionnaire » annule ce choix.
- **Journal des changements** : dans les réglages, sous « Administration », pour les administrateurs et les gestionnaires. Il garde chaque changement des exercices et des modèles communs, des objectifs, du texte placé dessous et de la page sécurité : qui, quand, et le texte avant et après. Un filtre ne garde que les changements de consignes de sécurité. Il commence à l'installation de cette version, chaque ligne est effacée après 12 mois, et personne ne peut le changer depuis l'application. Les changements des comptes et des séances privées n'y sont pas.
- **Limites** : 200 comptes, et 500 éléments ou 20 Mo par compte ordinaire.
- **Désactiver à nouveau les comptes** ne supprime rien, mais masque tout ce qui appartient à un compte jusqu'à leur réactivation.
- **Revenir à une version sans comptes** montrerait les séances de chacun à tout le monde. Restaurez plutôt la sauvegarde.

## E-mails des comptes

Désactivés par défaut. L'application peut utiliser un serveur SMTP existant pour prévenir une personne que son compte a été créé ou activé, lui envoyer un lien quand elle oublie son mot de passe, et signaler aux administrateurs qu'un compte attend. Les administrateurs peuvent aussi écrire aux personnes qui l'acceptent. Les comptes doivent être activés.

| Variable | Par défaut | Rôle |
|---|---|---|
| `APNEA_DECK_URL` | vide | Adresse publique de l'application, utilisée dans les liens |
| `APNEA_DECK_SMTP_HOST` | vide | Serveur SMTP. Vide : aucun e-mail |
| `APNEA_DECK_SMTP_PORT` | `587` | Port, souvent `465` avec `tls` |
| `APNEA_DECK_SMTP_SECURITY` | `starttls` | `starttls` ou `tls`. Le certificat est toujours vérifié |
| `APNEA_DECK_SMTP_USER` | vide | Identifiant, si le serveur en demande un |
| `APNEA_DECK_SMTP_PASSWORD` | vide | Mot de passe. Ne le mettez dans aucun dépôt public |
| `APNEA_DECK_SMTP_FROM` | vide | Adresse de l'expéditeur |

1. Réglez ces variables et redémarrez. L'application ne démarre pas si elles sont incomplètes, et dit pourquoi.
2. Dans « Mon compte », ajoutez la vôtre sous « Adresse e-mail », et ouvrez le lien reçu. Vous serez ensuite prévenu des comptes qui attendent d'être activés.
3. Dans « Gérer les comptes », touchez « Envoyer un e-mail d'essai ».

- **Les adresses** sont facultatives, utilisées seulement une fois confirmées par un lien, visibles par leur propriétaire et les administrateurs, et supprimées sur demande. Elles sont dans la base de données, donc aussi dans ses sauvegardes.
- **Liens** : un lien de mot de passe oublié fonctionne une fois, pendant 1 heure. L'administrateur n'en reçoit jamais : il utilise la commande sur le serveur.
- **Messages** : « Écrire un message », dans « Gérer les comptes », envoie un objet et un texte simple à un, plusieurs ou tous les comptes actifs dont l'adresse est confirmée et qui ont coché « Recevoir les messages de l'administrateur ». La case n'est pas cochée par défaut. Chaque personne reçoit son propre e-mail. Les réponses vont à `APNEA_DECK_SMTP_FROM`. Aucune copie n'est gardée, et un redémarrage pendant l'envoi perd les e-mails restants. Au plus 10 messages par jour : vérifiez combien d'e-mails votre fournisseur autorise.
- **Si le serveur de messagerie est en panne**, l'application continue de fonctionner, et l'administrateur peut toujours copier un lien de mot de passe à la main.
- **Limites** : 5 e-mails de mot de passe par heure pour chaque compte, 5 confirmations par jour pour chaque compte et chaque adresse, et 100 de ces e-mails par heure au total.

## Connexion avec OIDC

Désactivée par défaut. Chacun peut se connecter avec un fournisseur OpenID Connect existant, comme Authentik, en plus de l'identifiant et du mot de passe. Les comptes doivent être activés.

| Variable | Par défaut | Rôle |
|---|---|---|
| `APNEA_DECK_URL` | vide | Adresse publique de l'application, en HTTPS. La même que pour les e-mails |
| `APNEA_DECK_OIDC_ISSUER` | vide | Adresse de l'émetteur (issuer) du fournisseur, en HTTPS. Vide : pas d'OIDC |
| `APNEA_DECK_OIDC_CLIENT_ID` | vide | Identifiant du client |
| `APNEA_DECK_OIDC_CLIENT_SECRET` | vide | Secret du client. Ne le mettez dans aucun dépôt public |
| `APNEA_DECK_OIDC_NAME` | `SSO` | Nom affiché sur le bouton, 40 caractères au plus |

1. Chez le fournisseur, créez un client confidentiel. Son adresse de redirection est `APNEA_DECK_URL` suivie de `/oidc/callback`, par exemple `https://apnea.example.org/oidc/callback`. N'activez pas le chiffrement des jetons.
2. Réglez ces variables et redémarrez. L'application ne démarre pas si elles sont incomplètes, et dit pourquoi.
3. Connectez-vous avec votre mot de passe, ouvrez « Mon compte » et touchez « Relier à… ». Le compte administrateur est toujours créé par la commande sur le serveur.

- **Les comptes existants** sont reliés à la main, avec leur mot de passe. Ils ne sont jamais rapprochés par le nom.
- **Les nouvelles personnes** choisissent un pseudonyme, puis suivent `APNEA_DECK_REGISTRATION` comme tout le monde. Avec `closed`, seuls les comptes déjà reliés peuvent se connecter ainsi.
- **Ce qui est gardé** : l'adresse du fournisseur et l'identifiant technique qu'il donne à la personne. L'application ne demande ni l'adresse e-mail ni le nom.
- **Comptes sans mot de passe** : un compte créé ainsi n'en a pas. L'administrateur peut envoyer un lien de mot de passe, nécessaire avant de délier le compte, d'ajouter une adresse e-mail ou de changer de fournisseur.
- **Changer de fournisseur**, ou sa façon d'identifier les personnes (le « subject mode » dans Authentik), rompt les liaisons. Chacun se connecte avec son mot de passe et relie de nouveau son compte.
- **Si le fournisseur est en panne**, l'application continue de fonctionner, comme les mots de passe et les appareils déjà connectés.
- **Bloquer quelqu'un chez le fournisseur** ne le déconnecte pas de l'application : désactivez aussi son compte. Se déconnecter de l'application ne déconnecte pas du fournisseur.
- **Si la connexion échoue**, `docker logs apnea-deck` en donne la raison.

## Connecteur Claude

Désactivé par défaut. Chacun peut laisser [Claude](https://claude.com), l'assistant IA d'Anthropic, lire le contenu de son propre compte et proposer des séances. L'application devient un connecteur personnalisé pour Claude (un serveur MCP distant). Il faut les comptes, et une adresse publique en HTTPS. Sans eux, il reste désactivé, et `docker logs apnea-deck` dit pourquoi. Le reste de l'application n'a besoin d'aucun service extérieur.

| Variable | Par défaut | Rôle |
|---|---|---|
| `APNEA_DECK_CLAUDE` | désactivé | `1` active le connecteur |
| `APNEA_DECK_URL` | vide | Adresse publique de l'application, en HTTPS et sans chemin. La même que pour les e-mails |

1. Réglez ces variables et redémarrez.
2. Claude se connecte depuis les serveurs d'Anthropic, pas depuis le téléphone. Si un pare-feu ou un filtre protège l'application, laissez passer les [adresses publiées par Anthropic](https://platform.claude.com/docs/en/api/ip-addresses). Tous les clients d'Anthropic les partagent : elles ne remplacent donc pas la connexion.
3. Si un proxy inverse demande sa propre connexion, excluez-en `/mcp`, `/.well-known/oauth-protected-resource`, `/.well-known/oauth-authorization-server`, `/oauth/register` et `/oauth/token`.
4. Chacun ajoute ensuite un connecteur personnalisé dans Claude, sous « Customize », « Connectors » (noms anglais des menus de Claude), avec `APNEA_DECK_URL` suivie de `/mcp`, par exemple `https://apnea.example.org/mcp`. Claude ouvre l'application : la personne se connecte comme d'habitude, puis touche « Autoriser ». Il n'y a aucune clé à copier.

| | Sans la case des bilans | Avec la case |
|---|---|---|
| Lire ses propres séances et cycles, sans le nom de l'encadrant | Oui | Oui |
| Lire les exercices et les modèles, les siens, les fournis et les communs, et les objectifs des niveaux | Oui | Oui |
| Lire ses propres bilans : étapes, durées et remarques, jamais les incidents | Non | Oui |
| Proposer une séance ou un nouveau cycle, corriger une proposition pas encore relue | Oui | Oui |
| Changer, supprimer ou publier une séance, changer les contenus communs ou les textes de sécurité, voir les comptes | Non | Non |

- **Confidentialité** : ce que Claude lit quitte le serveur et va chez Anthropic. Les noms d'élèves et les informations de santé ne doivent être écrits ni dans l'application, ni dans la conversation avec Claude.
- **Relecture** : ce que Claude prépare arrive sous « À relire », à part des séances. Le serveur vérifie le format, pas si une séance est sûre : l'encadrant doit tout lire et l'adapter au groupe. L'introduction et ses consignes de sécurité sont toujours ajoutées par l'application.
- **Les administrateurs et les gestionnaires** ont les mêmes limites : Claude n'obtient jamais leurs droits supplémentaires.
- **Fin de l'accès** : « Couper l'accès », dans « Mon compte ». Il prend fin aussi après 90 jours sans utilisation, quand le mot de passe est changé ou réinitialisé, et quand le compte est désactivé. Un compte a un seul accès à la fois : relier Claude de nouveau le remplace.
- **Désactiver le connecteur** met fin à tous les accès. Les propositions déjà reçues peuvent toujours être relues.
- **Limites** : 50 propositions en attente et 100 écritures par jour pour chaque compte. Les propositions comptent dans son espace.

## Développement

```sh
APNEA_DECK_DATA=./data python3 app/server.py
python3 -m unittest discover tests
python3 tests/browser.py   # needs Playwright
```

`app/provided.json` répète les exercices, les modèles et les objectifs de la page, pour le connecteur Claude. Après les avoir changés dans la page, lancez `python3 tests/provided.py`. Les tests du navigateur vérifient qu'il est à jour.

Pousser une étiquette comme `v1.0.0` publie l'image sur `ghcr.io`, puis met à jour la [démo](#démo) sur GitHub Pages.

Chaque fusion qui change la page met aussi à jour un [aperçu](https://davidszerman.github.io/apnea-deck/preview/) de la prochaine version, à côté de la démo. Il peut contenir des erreurs : ne l'utilisez pas pour une vraie séance. Ses données sont séparées de celles de la démo.

La démo est la page de l'application, préparée par `demo/build.py`. Pour l'essayer sur votre ordinateur :

```sh
python3 demo/build.py /tmp/demo/apnea-deck
python3 demo/build.py /tmp/demo/apnea-deck/preview --preview   # the preview, in /apnea-deck/preview/
python3 -m http.server 8001 --directory /tmp/demo   # then open http://localhost:8001/apnea-deck/
```

Pour publier la démo d'un fork, réglez la source sur « GitHub Actions » dans Settings, Pages. Les forks qui portent un autre nom doivent aussi changer les chemins par défaut dans `demo/build.py`.

## Développé avec Claude

Ce projet est développé avec [Claude](https://claude.com), l'assistant IA d'Anthropic. [@davidszerman](https://github.com/davidszerman), encadrant d'apnée, définit les besoins, relit les changements et décide de ce qui est fusionné. Claude écrit la plus grande partie du code, des tests et de la documentation.

## Contribuer

Les signalements d'erreurs et les suggestions sont les bienvenus dans les tickets, en français ou en anglais.

## Licence

[MIT](LICENSE)
