# API Home Assistant et dashboard

Les champs thermiques des actions et des réponses sont exprimés en degrés Celsius. Les horodatages renvoyés sont ISO 8601 en UTC. Une date sans décalage est interprétée dans le fuseau Home Assistant. Pendant le changement d’heure, préciser le décalage pour une heure répétée. Une heure locale inexistante est rejetée. Utiliser une date future à moins d’un an.

## Actions

| Action | Utilisation |
| --- | --- |
| `schedule_arrival` | Confirme ou remplace l’arrivée avec `arrival`, `temperature` et `absence_temperature` facultative. Envoyer à nouveau l’arrivée et toutes les valeurs utiles pour modifier la date ou la cible. |
| `cancel_arrival` | Annule l’arrivée confirmée. |
| `start_now` | Avance le démarrage d’une arrivée confirmée. |
| `recalculate` | Actualise les mesures et la prévision. |
| `resume` | Libère la suspension manuelle ou remet à zéro le compteur de tentatives de pilotage. |
| `import_history` | Lance l’analyse Recorder en tâche de fond. |
| `reset_learning` | Requiert les droits administrateur et `confirm: true`. Exclut les épisodes antérieurs à la réinitialisation. |
| `get_status` | Renvoie un résultat sans modifier le planning. |

Exemple dans une automatisation Home Assistant

```yaml
action: smart_thermal_planner.schedule_arrival
data:
  arrival: "2027-01-08T20:00:00+01:00"
  temperature: 19
  absence_temperature: 10
```

## REST et WebSocket

- Envoyer `POST /api/services/smart_thermal_planner/schedule_arrival` avec les mêmes champs en JSON. Pour annuler, envoyer `POST /api/services/smart_thermal_planner/cancel_arrival` avec `{}`.
- Envoyer `POST /api/services/smart_thermal_planner/get_status?return_response` avec `{}` et lire `service_response`. Pour les seules températures, `GET /api/states/<entity_id>` renvoie les états des capteurs correspondant à l’appareil du planificateur. Les identifiants sont propres à l’installation.
- En WebSocket, utiliser `call_service` avec `domain: smart_thermal_planner`, le nom de l’action, et `service_data` pour les champs éventuels. Pour `get_status`, envoyer `return_response: true` et lire `result.response`.

Le statut inclut `indoor`, `outdoor_mitsubishi`, `outdoor_used`, `outdoor_source`, `status`, `phase`, `decision`, `arrival`, `target`, `planned_start`, `estimated_target`, `predicted_arrival`, `model_quality` et les indicateurs `flags`. `forecast_curve` et `actual_curve` sont des paires `[horodatage UTC, °C]`. `sessions` contient les dernières sessions de planification, avec `simulation` pour celles conduites en simulation. `recent_episodes` présente des agrégats historiques et des poids de confiance. `backtest` donne les effectifs et erreurs hors entraînement. Les données indisponibles sont renvoyées à `null` ou sous forme de collection vide.

Conserver l’authentification du dashboard, utiliser un relais côté serveur et appliquer ses contrôles de droits aux routes de lecture et de modification. Le jeton Home Assistant reste dans la configuration serveur. Le [client JavaScript réutilisable](../examples/dashboard-api.mjs) s’intègre à ce relais. [Référence REST](https://developers.home-assistant.io/docs/api/rest/) · [Référence WebSocket](https://developers.home-assistant.io/docs/api/websocket/)

## English usage

Retrieve `get_status` with a service response to read indoor and Mitsubishi outdoor temperatures, schedule state, forecast and actual curves, older sessions, and learning metrics. Set or replace an arrival with `schedule_arrival` by sending the arrival date, target temperature and optional absence temperature. Use `cancel_arrival` to clear it. Reuse the dashboard’s existing authentication on your server and keep the Home Assistant credential server-side. The JavaScript example implements these calls. Curves use UTC ISO timestamps and Celsius, and unavailable values can be null.
