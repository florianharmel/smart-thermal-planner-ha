# Feuille de route

## Phase 1 — Planification et Recorder

- Config Flow, Options Flow et registre d’entités natif pour un salon.
- Import Recorder initial et incrémental, épisodes de chauffage et refroidissement, prédiction avec marge, validation rétrospective initiale.
- Brouillon et confirmation, mode simulation, reprise persistante, pilotage du thermostat virtuel avec confirmation d’état et réessais bornés.
- Archive Home Assistant, metadata HACS, exemple Lovelace natif, actions et contrat d’API.
- Validation locale avec Core 2026.11.3. Valider prochainement sur une instance de test à partir de l’historique réel, de la sonde extérieure MELCloud Home et des valeurs effectivement remontées par Versatile Thermostat.

## Phase 2 — Précision sur données réelles

- Comparer les erreurs selon la température extérieure, la durée d’inoccupation et la phase de montée en température.
- Enrichir le test rétrospectif par rapport à une hypothèse constante et étalonner les marges sur les erreurs hors entraînement.
- Tester un modèle RC à un état et le retenir uniquement s’il améliore les prévisions. Examiner l’intérêt d’un état supplémentaire pour l’inertie des murs avec suffisamment de données.

## Phase 3 — Interface et notifications

- Carte facultative `smart-thermal-planner-card` adaptée au mobile, vue d’apprentissage, courbes observées et prévues.
- Notifications Home Assistant facultatives et intégration au dashboard web avec son authentification existante.

## Phase 4 — Énergie

- Vérifier la résolution et les délais GreenAlp. Estimer la consommation de fond et évaluer la fréquence à laquelle cette estimation peut être révisée.
- Séparer l’énergie mesurée du logement, le fond et l’estimation supplémentaire. Évaluer les départs selon les horaires, le temps extérieur et l’incertitude avant d’introduire coût et stratégies.
