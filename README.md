# Smart Thermal Planner

[English documentation](docs/en.md) · [API du dashboard](docs/api.md) · [Feuille de route](ROADMAP.md)

Smart Thermal Planner apprend à partir de Recorder et estime quand préchauffer le salon pour une arrivée donnée. Le SwitchBot fournit la température de la pièce et la sonde extérieure MELCloud Home sert de référence locale. Versatile Thermostat en mode `over_climate` garde la régulation de la Mitsubishi. Smart Thermal Planner utilise uniquement les actions publiques du thermostat virtuel.

```mermaid
flowchart LR
    S[SwitchBot du salon] --> P[Smart Thermal Planner]
    O[Sonde extérieure Mitsubishi] --> P
    R[Recorder] --> P
    W[Météo facultative] -.-> P
    A[Arrivée confirmée] --> P
    P --> V[Versatile Thermostat]
    V --> M[MELCloud Home]
    M --> H[PAC Mitsubishi]
```

## Installation depuis le Marketplace

Home Assistant Core 2026.11.3 ou ultérieur est requis. Cette version de Home Assistant intègre le Marketplace, qui reprend les dépôts personnalisés de HACS.

1. Ouvrir **Paramètres → Marketplace → Ajouter depuis un lien**. Saisir `florianharmel/smart-thermal-planner-ha`, connecter GitHub si demandé et choisir **Intégration** si le type est demandé. [Guide des dépôts personnalisés](https://www.home-assistant.io/integrations/marketplace/#custom-repositories)
2. Ouvrir **Smart Thermal Planner** dans le Marketplace et sélectionner **Installer**. Si Home Assistant demande de redémarrer, le faire depuis **Paramètres → Système → Réparations**.
3. Si la configuration ne s’ouvre pas automatiquement, aller dans **Paramètres → Appareils et services → Ajouter une intégration → Smart Thermal Planner**.

Pour une installation manuelle, extraire l’archive dédiée d’une [version publiée](https://github.com/florianharmel/smart-thermal-planner-ha/releases) dans le dossier de configuration Home Assistant. Le manifeste doit se trouver dans `custom_components/smart_thermal_planner/manifest.json`. Redémarrer Home Assistant puis ajouter l’intégration depuis **Appareils et services**.

## Configuration du salon

1. Dans **Outils de développement → États**, repérer le `climate` de **Versatile Thermostat**, le capteur de température **SwitchBot** du salon et la température extérieure **MELCloud Home**. Sélectionner le thermostat virtuel et le SwitchBot. L’entité Mitsubishi originale est facultative et sert à l’analyse et au contrôle de disponibilité.
2. Choisir le capteur **Outdoor temperature** de l’appareil MELCloud Home. Home Assistant le crée lorsque l’unité fournit la mesure et le relève toutes les 15 minutes. Sur une variante qui expose la température comme attribut numérique, sélectionner l’entité porteuse et saisir le nom exact de l’attribut. Confirmer l’origine de la mesure dans les états. Un capteur extérieur local et une entité météo horaire sont facultatifs. [Documentation MELCloud Home](https://www.home-assistant.io/integrations/melcloud_home/)
3. Vérifier la plage et le pas de consigne de Versatile Thermostat, avec 10 °C en absence et 19 °C au retour comme valeurs proposées. Laissez le mode simulation activé. Dans **Options**, les paramètres de fraîcheur, d’apprentissage et d’anticipation sont ajustables. Les valeurs initiales principales sont 0,8 °C/h, 60 min de marge, 48 h d’anticipation et une réévaluation toutes les 5 min.
4. Si l’un des identifiants a changé depuis la période historique, renseigner l’ancien identifiant dans les options. Les renommages en cours d’exécution mettent à jour les sources configurées et conservent un alias par source principale. Utiliser uniquement des alias correspondant à la même mesure ou au même appareil.

## Première arrivée

Sur l’appareil **Smart Thermal Planner — Salon**, choisir la date et l’heure d’arrivée, la température cible et la température d’absence. Appuyer sur **Confirmer l’arrivée**. Les modifications des champs de brouillon prennent effet à la prochaine confirmation. Une action `schedule_arrival` confirme directement, et permet aussi de remplacer l’arrivée. [Exemple de tableau de bord Lovelace natif](examples/lovelace.yaml) · [Actions et API](docs/api.md)

Avec un salon à 10 °C, une cible à 19 °C, un extérieur à 2 °C et l’hypothèse initiale, un chauffage estimé à 11 h 15 plus 1 h de marge donne un début à 7 h 45 pour une arrivée à 20 h. Un modèle appris tient compte du refroidissement avant l’heure de démarrage et peut avancer ou retarder le départ. Une ETA peut rester inconnue lorsque la simulation borne son horizon sans atteindre la cible.

Le mode simulation suit les mêmes étapes de planification et de mesure. Le passage au mode réel se fait avec l’interrupteur **Mode simulation** et efface l’arrivée confirmée. Confirmer ensuite une nouvelle arrivée. Le réglage **Appliquer la consigne d’absence** est désactivé par défaut. Quand il est activé, il s’applique uniquement à une arrivée confirmée. Après l’arrivée, Versatile Thermostat maintient la consigne de confort. Une annulation conserve la consigne en cours par défaut. L’option de retour à la consigne d’absence tente de la vérifier lors de l’annulation après une commande de confort confirmée et signale tout échec.

## Apprentissage, fraîcheur et fiabilité

- L’intégration demande par défaut les 30 derniers jours à Recorder. La profondeur réelle dépend de la purge, des exclusions et des rapports historiques disponibles. Un import initial, une réanalyse manuelle et une mise à jour incrémentale horaire utilisent les états observés dans Recorder. Les intervalles sont alignés en UTC. Les grandes lacunes sont exclues et seules des fenêtres agrégées sont conservées.
- Les épisodes utilisent les transitions HVAC et l’évolution du SwitchBot. Un mode `heat` seul reste un indice insuffisant. Pour la PAC historique, une hausse cohérente pendant au moins une heure, avec un écart à la consigne, peut constituer une observation de poids faible. Vérifier la signification de `hvac_action` avant d’activer l’option dédiée. La documentation Air-to-Air de MELCloud Home liste le mode et la ventilation. Un état physique du compresseur exige une télémétrie dédiée. La présence configurée, les sauts intérieurs et les variations incohérentes écartent certaines périodes perturbées.
- L’estimation de chauffe prend une médiane pondérée par la récence, la confiance et la similarité thermique. Un nombre limité d’épisodes augmente le poids de l’hypothèse initiale. Le refroidissement dépend de l’écart intérieur–extérieur lorsque l’historique est suffisant. Les températures extérieures de repli servent à la planification. L’apprentissage des vitesses privilégie les épisodes alignés avec une mesure Mitsubishi.
- L’extérieur utilisé suit cet ordre : Mitsubishi, capteur local de repli, météo, puis dernière mesure locale dans la limite de deux fois l’âge maximal. Les dates correspondent aux rapports Home Assistant. Pour un attribut, l’horodatage de l’entité est le seul indicateur disponible et peut refléter d’autres attributs. Choisir le capteur dédié quand il existe.
- Les prévisions horaires partent de la mesure locale et sont corrigées après cinq comparaisons météo et Mitsubishi. La correction est une médiane filtrée. Sans prévision, l’hypothèse extérieure perd progressivement jusqu’à 1 °C et le niveau de confiance baisse. Le mode, la consigne et le preset de Versatile Thermostat détectent une intervention manuelle. Les seuls changements d’activité, de ventilateur ou de température mesurée laissent le pilotage intact.
- Une mesure intérieure périmée ou incohérente suspend les nouvelles commandes. Si la PAC diagnostique est configurée, son indisponibilité suspend également les commandes. Une commande doit être confirmée par l’état du thermostat et les tentatives sont bornées. Une action interrompue au redémarrage ou une intervention manuelle demande **Reprendre le pilotage**. Un préchauffage déjà engagé peut continuer au-delà de l’arrivée. Une arrivée dépassée avant tout démarrage demande **Démarrer maintenant** ou une nouvelle date.
- La cible est déclarée stabilisée après des rapports distincts au-dessus de la cible moins la tolérance (0,5 °C et 15 min par défaut). Le test rétrospectif prédit chaque épisode avec les seuls épisodes terminés auparavant et avec la température extérieure connue au départ. Les indicateurs incluent le nombre de cas et l’erreur absolue moyenne en température. L’erreur de durée utilise le sous-ensemble des épisodes finissant près de leur consigne.

## Dépannage et entretien

En cas de doute, consulter l’état, le motif de décision, la source extérieure, l’âge de la mesure, la marge et le statut d’import. Si Recorder est vide, vérifier ses exclusions et la durée de conservation avant de relancer l’analyse. En cas d’erreur de consigne, vérifier la borne maximale et les incréments du thermostat virtuel. Une mise à jour de la puissance réelle ou de la production de chaleur dépend de la télémétrie disponible sur l’installation.

La carte Lovelace dédiée et l’analyse GreenAlp sont décrites dans la feuille de route. Une estimation de la consommation par session de chauffe exige une résolution temporelle adéquate et une méthode d’attribution validée.

Pour désinstaller, supprimer l’entrée dans **Appareils et services** puis retirer le composant depuis le **Marketplace** ou de `custom_components` pour une installation manuelle. Redémarrer Home Assistant si demandé. Le retrait de l’entrée efface le fichier de stockage de Smart Thermal Planner. Recorder applique sa politique habituelle à son propre historique.

## Développement

```sh
uv sync --no-install-project --python 3.14
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run python -m simulator.thermal
```

Les tests d’intégration lancent une instance Core isolée avec une base Recorder temporaire et des services climate simulés. [Références et décisions techniques](docs/references.md)
