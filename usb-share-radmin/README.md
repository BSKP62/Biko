# USB Share Radmin 1.7.6

Logiciel pour **partager des périphériques USB à distance** (clé USB, imprimante, dongle,
manette, Arduino, lecteur de cartes, etc.) entre plusieurs PC reliés par **Radmin VPN**.

Le périphérique branché sur le PC A apparaît sur le PC B **comme s'il y était branché
physiquement**, même si les deux PC sont à des kilomètres l'un de l'autre.

![Utiliser un USB distant](docs/capture-utiliser.png)

## Câble de diagnostic USB avec Radmin VPN

Sur le PC du véhicule, conservez la connexion Internet par Wi-Fi ou par téléphone.
Dans **Partager mes USB**, laissez **Mode diagnostic USB** coché. Ce mode est
réactivé à chaque ouverture et bloque les nouveaux partages des téléphones et
cartes réseau détectés, même avec la commande de partage forcé.

- Vérifiez les anciens partages et les règles de partage automatique.
- Si le câble est branché et identifié, vérifiez sa ligne puis cliquez sur **Partager**.
- Pour un câble au nom générique, avant de le brancher, cliquez sur **Repérer le câble**.
  Validez, attendez le message puis branchez seulement le câble. Vous avez 60 secondes.
  Vérifiez la ligne sélectionnée et cliquez sur **Partager**. Ne débranchez pas un appareil en cours d’utilisation.
- Pendant le repérage, une règle automatique existante est suspendue pour un nouvel appareil
  détecté. La règle reste enregistrée et peut s’appliquer après retrait ou redémarrage.
- Sur le PC du technicien, installez si nécessaire le pilote du fabricant.
  Sélectionnez le PC du véhicule puis le câble et cliquez sur **Connecter à ce PC**.

Le repérage compare les ports et les identifiants USB. Il ne prouve pas que le
nouveau périphérique est un câble de diagnostic. Si le pilote présente le câble
comme une carte réseau, le mode diagnostic bloque le partage. Vérifiez le matériel.
Les captures de la version initiale peuvent différer.

## Comment ça marche

```
 PC A (partage)                    Radmin VPN                     PC B (utilise)
 ┌──────────────┐          réseau virtuel 26.x.x.x           ┌──────────────┐
 │ Clé USB      │                                            │ Clé USB      │
 │   │          │      TCP 3240 (USB/IP)                     │ (virtuelle)  │
 │ usbipd-win ──┼────────────────────────────────────────────┼─► usbip-win2 │
 │ USB Share    │      UDP 32401 (découverte automatique)    │ USB Share    │
 │ Radmin       │◄──────────────────────────────────────────►│ Radmin       │
 └──────────────┘                                            └──────────────┘
```

* **Radmin VPN** crée un réseau local virtuel entre les PC (adresses `26.x.x.x`).
* Le transport USB utilise le protocole standard **USB/IP**, avec des pilotes libres et signés :
  * [usbipd-win](https://github.com/dorssel/usbipd-win/releases) sur le PC qui **partage** ;
  * [usbip-win2](https://github.com/vadimgrn/usbip-win2/releases) sur le PC qui **utilise**.
* **USB Share Radmin** pilote ces outils avec une interface simple. Il ajoute :
  * la détection automatique de votre adresse Radmin ;
  * la **découverte automatique** des PC qui partagent sur votre réseau Radmin ;
  * la reconnexion automatique si la liaison saute ;
  * la configuration du pare-feu, limitée au réseau Radmin.

## Fonctions

| Fonction | Où |
|---|---|
| Partager / arrêter le partage d'un USB, partage forcé | Partager mes USB |
| **Type d'appareil reconnu** (interface de diagnostic, série, stockage, imprimante, dongle…) | Partout |
| **Surnoms** (« Valise diag atelier »), visibles aussi par les autres PC | Partager mes USB → Renommer… |
| **Partage automatique au branchement** d’un modèle, hors téléphones et cartes réseau détectés | Clic droit → Partager automatiquement |
| **« Utilisé par »** : quel PC utilise l'appareil, et bouton **Déconnecter le PC distant** | Partager mes USB |
| Découverte automatique des PC, état **Disponible / Occupé / Connecté ici** de chaque appareil | Utiliser un USB distant |
| **Qualité de connexion** en continu, avec conseils pour le diagnostic | Utiliser un USB distant |
| Reconnexion automatique après une coupure | Utiliser un USB distant |
| **Contrôle d'accès** : tout le réseau Radmin ou seulement les PC autorisés (pare-feu Windows) | Paramètres |
| **Démarrage avec Windows**, réduit, sans demande d'autorisation à chaque fois | Paramètres |
| **Icône près de l'horloge** et **notifications** (connexion, déconnexion, appareil pris, qualité dégradée) | Paramètres |
| **Demander la libération** d'un appareil occupé : l'autre PC reçoit une fenêtre « Libérer / Refuser » (refus automatique après 60 s) | Utiliser un USB distant |
| **Connecter dès qu'il se libère** : file d'attente, connexion automatique dès que l'appareil est libre | Utiliser un USB distant |
| **Historique d'utilisation** (qui, quoi, quand), export vers Excel | Historique |
| **Mises à jour automatiques** : vérification au démarrage, installation en un clic | Paramètres |
| **Installation automatique d'usbipd-win et d'usbip-win2**, inclus dans le .exe (signature vérifiée, installation silencieuse) | Partager / Utiliser |
| **Rapport de dépannage** : un .zip sur le Bureau, avec le journal et l'état des outils, à envoyer en cas de problème | Diagnostic & journal |
| **Journal enregistré** sur le disque (`%APPDATA%\USBShareRadmin`) | Diagnostic & journal |

![Partager mes USB](docs/capture-partager.png)

![Paramètres](docs/capture-parametres.png)

![Historique](docs/capture-historique.png)

## Installation (Windows 10 / 11)

Sur les deux PC, installez [Radmin VPN](https://www.radmin-vpn.com/) et rejoignez
le même réseau privé. Python est nécessaire uniquement pour exécuter les sources.

**Mise à jour locale 1.7.6**. Fermez complètement la version précédente, y compris son icône près de l’horloge. Extrayez cette archive puis lancez le fichier USBShareRadmin.exe sur les deux PC. Le lien public GitHub peut encore proposer une version antérieure.

**Un seul téléchargement** : `USBShareRadmin.exe` contient déjà les installeurs officiels
d'**usbipd-win** (pour partager) et d'**usbip-win2** (pour utiliser). Aucun autre fichier à
chercher, et pas besoin d'Internet pour les installer.

* Sur le **PC qui partage** (le client avec le câble) : onglet « Partager mes USB », bouton
  **Installer automatiquement** dans le bandeau rouge. Le pare-feu est configuré ensuite.
* Sur le **PC qui utilise** (le technicien) : onglet « Utiliser un USB distant », bouton
  **Installer automatiquement** dans le bandeau rouge, puis **redémarrez le PC** (pilote USB).

Dans les deux cas, la **signature numérique** de l'installeur est vérifiée avant l'installation,
qui se fait sans fenêtre à suivre.

![Installation automatique](docs/capture-installation.png)

(Installation manuelle possible : [usbipd-win](https://github.com/dorssel/usbipd-win/releases), fichier `.msi`.)

(Installation manuelle possible aussi : [usbip-win2](https://github.com/vadimgrn/usbip-win2/releases), fichier `.exe` x64.)

Les deux outils intégrés sont distribués avec leurs licences respectives, redistribués sans
modification ; leurs licences et l'adresse de leur code source sont incluses dans le logiciel.

> Un même PC peut faire les deux : il suffit d'installer les deux outils.

## Utilisation

Lancez `lancer.bat` (ou `USBShareRadmin.exe`). Acceptez la demande de droits administrateur :
ces droits sont obligatoires pour partager ou connecter un USB.

### Sur le PC qui partage (onglet « Partager mes USB »)

1. Cliquez une fois sur **Appliquer le pare-feu**. Cela autorise uniquement le réseau Radmin
   `26.0.0.0/8`.
2. Sélectionnez le périphérique, puis cliquez sur **Partager** (ou double-cliquez dessus).
3. Laissez **Annoncer sur Radmin** coché pour que les autres PC vous trouvent automatiquement.

Pour un clavier ou une souris en cours d'utilisation, faites un clic droit puis **Partager (forcé)**.

### Sur le PC qui utilise (onglet « Utiliser un USB distant »)

1. Le PC qui partage apparaît tout seul dans la liste, en général en quelques secondes. Sinon, tapez
   son IP Radmin (affichée dans la fenêtre Radmin VPN) puis cliquez sur **Ajouter**.
2. Sélectionnez le PC : ses périphériques partagés s'affichent.
3. Sélectionnez un périphérique, puis cliquez sur **Connecter à ce PC**. Windows le détecte comme
   un nouveau périphérique USB.
4. Pour le rendre, sélectionnez-le en bas, puis cliquez sur **Déconnecter**.

### Qualité de connexion (diagnostic à distance)

Le cadre **Qualité de connexion** mesure en continu le délai vers le PC sélectionné et vers chaque
PC dont vous utilisez un USB. La mesure porte sur le port USB/IP réel (TCP 3240) :

| Indicateur | Délai | Conseil |
|---|---|---|
| 🟢 Excellente | moins de 40 ms | Diagnostic OK |
| 🟢 Bonne | 40 à 80 ms | Diagnostic OK |
| 🟠 Moyenne | 80 à 150 ms, ou délai irrégulier | Lecture des défauts et données en direct ; évitez le codage |
| 🔴 Mauvaise | plus de 150 ms, très irrégulier ou pertes | Risque de coupure : diagnostic déconseillé |
| ⚪ Injoignable | pas de réponse | Vérifiez Radmin, usbipd-win et le pare-feu |

Le logiciel demande une confirmation avant de connecter un USB sur une connexion mauvaise. Si la
connexion se dégrade pendant l'utilisation, un avertissement s'affiche dans le journal.

> ⚠️ **Ne programmez ou ne flashez jamais un calculateur à travers une connexion à distance**,
> quelle que soit la qualité affichée : une coupure pendant l'écriture peut le rendre inutilisable.
> Si le délai est mauvais, vérifiez dans Radmin VPN que la connexion est **directe** et non relayée.

Si **Reconnexion auto** est coché, le logiciel tente de rétablir les connexions enregistrées avec le même modèle USB. Après une mise à jour depuis la version 1.7.3, reconnectez manuellement une première fois chaque appareil. Deux exemplaires du même modèle peuvent partager les mêmes identifiants.

## Partage d’une carte réseau sous Windows

Pour une interface ENET ou DoIP uniquement, le mode général reste accessible en décochant **Mode diagnostic USB** pour la session. Une carte USB Ethernet destinée à la voiture doit être distincte de celle qui assure Internet. Le partage manuel vérifie l’identité USB et les routes connues de Windows avant chaque action. La confirmation vaut pour un seul partage. Si le logiciel ne peut pas identifier une carte suspectée d’être une interface réseau, il bloque l’action. Installez le pilote approprié et vérifiez la configuration réseau.

Les cartes réseau et téléphones détectés sont exclus du partage automatique. Cliquer sur **Arrêter le partage** désactive également la règle automatique du modèle. La version 1.7.6 ne déconnecte pas les appareils déjà partagés par une version antérieure. Relisez cette liste lors de la mise à jour.

## Recompiler sous Windows x64

Avec Python 3.12 x64, lancez `build_exe.bat`. Le script récupère les deux installateurs officiels si nécessaire, vérifie leurs empreintes SHA-256, exécute les tests et écrit `dist/USBShareRadmin.exe`. Une connexion Internet est requise pour préparer les dépendances. Les licences à inclure se trouvent dans `bundled/`.

Tests de l’interface avec simulation des commandes en exécutant `python tests/gui_scenarios.py` dans une session graphique de test. Le fichier `tests/windows_smoke.py` est réservé à une machine Windows de test vierge et isolée. Il installe des pilotes et change les règles du pare-feu.

## Linux

Le logiciel fonctionne aussi sous Linux, avec les outils `usbip` du noyau :

```bash
sudo apt install linux-tools-generic hwdata python3-tk   # Debian/Ubuntu
sudo python3 -m usbshare
```

## Dépannage

| Problème | Solution |
|---|---|
| « Radmin VPN non détecté » | Lancez Radmin VPN et vérifiez que vous êtes bien connecté au réseau. |
| Le PC distant n'apparaît pas | Ajoutez son IP Radmin à la main. La découverte par broadcast peut être bloquée. |
| « Tester la connexion » échoue | Sur le PC qui partage : usbipd-win doit être installé, et vous devez avoir cliqué sur **Appliquer le pare-feu**. |
| La connexion échoue | Le périphérique est peut-être déjà utilisé par un autre PC. Une seule connexion est possible à la fois. |
| Lenteur ou coupures | Le débit dépend de la liaison Radmin (relais ou connexion directe). Les clés USB et les imprimantes fonctionnent bien ; les webcams HD demandent une bonne connexion. |

L'onglet **Diagnostic & journal** indique ce qui est installé et l'historique des opérations.

## Sécurité

USB/IP n'a pas de mot de passe. Par défaut, **tout membre de votre réseau Radmin** peut se
connecter à un périphérique partagé. Pour limiter l'accès :

1. Onglet **Paramètres** → « Seulement les PC autorisés ».
2. Ajoutez les IP Radmin autorisées (ou « Ajouter les PC détectés »).
3. Cliquez sur **Appliquer (pare-feu Windows)**.

Le logiciel vérifie les règles USB/IP qu’il gère sur le port 3240 pour ces adresses. Il désactive dans les deux modes la règle
« usbipd » installée par usbipd-win, qui autorise par défaut tout le sous-réseau local. Si vous
mettez à jour usbipd-win, cliquez de nouveau sur « Appliquer ».

Radmin VPN chiffre déjà le trafic entre les PC. Utilisez un réseau Radmin privé, protégé par
mot de passe.

## Développement

```
usbshare/
  backend.py    pilotage d'usbipd-win / usbip-win2 / usbip Linux + analyse des sorties
  devices.py    reconnaissance du type d'appareil
  guard.py      vérification des cartes USB et des routes Windows
  firewall.py   vérification du pare-feu effectif
  tray.py       icône près de l'horloge + notifications (pystray)
  autostart.py  démarrage avec Windows (Planificateur de tâches)
  history.py    historique d'utilisation (CSV) + journal sur disque
  updater.py    vérification / installation des mises à jour (GitHub)
  report.py     rapport de dépannage (.zip)
  installer.py  installation d'usbipd-win / usbip-win2 inclus (signature vérifiée)
  discovery.py  découverte automatique (UDP 32401, JSON)
  netutil.py    détection de l'IP Radmin, test de port
  config.py     préférences (%APPDATA%\USBShareRadmin\config.json)
  gui.py        interface tkinter
tests/          tests unitaires :  python -m unittest discover -s tests
```
