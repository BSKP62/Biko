# USB Share Radmin

Logiciel pour **partager des périphériques USB à distance** (clé USB, imprimante, dongle,
manette, Arduino, lecteur de cartes, etc.) entre plusieurs PC reliés par **Radmin VPN**.

Le périphérique branché sur le PC A apparaît sur le PC B **comme s'il y était branché
physiquement**, même si les deux PC sont à des kilomètres l'un de l'autre.

![Utiliser un USB distant](docs/capture-utiliser.png)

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
| **Partage automatique au branchement** d'un modèle d'appareil, sur n'importe quel port | Clic droit → Partager automatiquement |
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

Sur **les deux PC** :

1. Installez [Radmin VPN](https://www.radmin-vpn.com/). Créez un réseau sur un PC et
   rejoignez-le avec l'autre.
2. Installez [Python 3](https://www.python.org/downloads/) en cochant « Add python.exe to PATH »
   (inutile si vous utilisez le `.exe` téléchargé depuis GitHub, voir plus bas).
3. Copiez le dossier `usb-share-radmin`.

**Deux liens directs**, un par PC (le même logiciel, qui s'adapte selon le fichier) :

* PC qui partage le câble : https://github.com/BSKP62/Biko/releases/download/usb-share-radmin-latest/USBShareRadmin-PC-Partage.exe
* PC du technicien : https://github.com/BSKP62/Biko/releases/download/usb-share-radmin-latest/USBShareRadmin-PC-Technicien.exe

Chaque version ouvre directement le bon onglet et installe toute seule l'outil nécessaire.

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

Les deux outils inclus sont des logiciels libres (licence GPL-3.0), redistribués sans
modification ; leurs licences et l'adresse de leur code source sont incluses dans le logiciel.

> Un même PC peut faire les deux : il suffit d'installer les deux outils.

## Utilisation

Lancez `lancer.bat` (ou `USBShareRadmin.exe`). Acceptez la demande de droits administrateur :
ces droits sont obligatoires pour partager ou connecter un USB.

### Sur le PC qui partage (onglet « Partager mes USB »)

1. Cliquez une fois sur **Ouvrir le pare-feu**. Cela autorise uniquement le réseau Radmin
   `26.0.0.0/8`.
2. Sélectionnez le périphérique, puis cliquez sur **Partager** (ou double-cliquez dessus).
3. Laissez **Annoncer sur Radmin** coché pour que les autres PC vous trouvent automatiquement.

Pour un clavier ou une souris en cours d'utilisation, faites un clic droit puis **Partager (forcé)**.

### Sur le PC qui utilise (onglet « Utiliser un USB distant »)

1. Le PC qui partage apparaît tout seul dans la liste, au bout de 5 secondes maximum. Sinon, tapez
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

Si **Reconnexion auto** est coché, le périphérique est reconnecté automatiquement quand la
connexion Radmin revient, ou au prochain lancement du logiciel.

## Télécharger le .exe (sans installer Python)

Le `.exe` est construit automatiquement par GitHub à chaque modification du logiciel :

1. Ouvrez l'onglet **Actions** du dépôt sur GitHub.
2. Cliquez sur la dernière exécution réussie (coche verte) de « USB Share Radmin - construire le .exe ».
3. En bas de la page, dans **Artifacts**, téléchargez **USBShareRadmin-windows** : c'est un `.zip`
   qui contient `USBShareRadmin.exe`.

Il suffit de copier ce `.exe` sur chaque PC : Python n'est pas nécessaire.

## Créer le .exe soi-même

Sur un PC Windows avec Python, double-cliquez sur `build_exe.bat`. Le fichier
`dist\USBShareRadmin.exe` est créé : il fonctionne sans Python et demande les droits
administrateur au démarrage.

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
| « Tester la connexion » échoue | Sur le PC qui partage : usbipd-win doit être installé, et vous devez avoir cliqué sur **Ouvrir le pare-feu**. |
| La connexion échoue | Le périphérique est peut-être déjà utilisé par un autre PC. Une seule connexion est possible à la fois. |
| Lenteur ou coupures | Le débit dépend de la liaison Radmin (relais ou connexion directe). Les clés USB et les imprimantes fonctionnent bien ; les webcams HD demandent une bonne connexion. |

L'onglet **Diagnostic & journal** indique ce qui est installé et l'historique des opérations.

## Sécurité

USB/IP n'a pas de mot de passe. Par défaut, **tout membre de votre réseau Radmin** peut se
connecter à un périphérique partagé. Pour limiter l'accès :

1. Onglet **Paramètres** → « Seulement les PC autorisés ».
2. Ajoutez les IP Radmin autorisées (ou « Ajouter les PC détectés »).
3. Cliquez sur **Appliquer (pare-feu Windows)**.

Le logiciel n'autorise alors le port 3240 que pour ces adresses. Il désactive aussi la règle
« usbipd » installée par usbipd-win, qui autorise par défaut tout le sous-réseau local. Si vous
mettez à jour usbipd-win, cliquez de nouveau sur « Appliquer ».

Radmin VPN chiffre déjà le trafic entre les PC. Utilisez un réseau Radmin privé, protégé par
mot de passe.

## Développement

```
usbshare/
  backend.py    pilotage d'usbipd-win / usbip-win2 / usbip Linux + analyse des sorties
  devices.py    reconnaissance du type d'appareil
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
