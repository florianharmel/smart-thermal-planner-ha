# Références techniques

- Config entries, Options Flow, cycle de vie, conventions de manifestes et entités. [Home Assistant Contributors](https://contributors.home-assistant.io/core/integrations/config-flow/)
- Historique de Recorder à partir de `get_significant_states` et du worker de Recorder. Le projet centralise cet appel pour faciliter les changements de version de Core. [Recorder](https://www.home-assistant.io/integrations/recorder/) · [API d’historique de Core 2026.11.3](https://github.com/home-assistant/core/blob/2026.11.3/homeassistant/components/recorder/history/__init__.py)
- Distinction entre les modes et l’activité HVAC et actions de consigne et de mode. [Climate](https://www.home-assistant.io/integrations/climate/) · [Contrat de l’entité Climate](https://github.com/home-assistant/developers.home-assistant/blob/master/docs/core/entity/climate.md)
- Température extérieure MELCloud Home et capacités des appareils Air-to-Air. [Intégration native](https://www.home-assistant.io/integrations/melcloud_home/) · [Variante communautaire](https://github.com/andrew-blake/melcloudhome)
- Entité thermostat virtuel et régulation `over_climate`. [Versatile Thermostat](https://github.com/jmcollin78/versatile_thermostat)
- Prévisions par l’action `weather.get_forecasts`. [Weather](https://www.home-assistant.io/integrations/weather/)
- Deux approches examinées sur leurs documentations : préchauffage découplé du thermostat via signaux dans ha-preheat, pilotage adaptatif avec Versatile Thermostat dans Intelligent Heating Pilot. Les deux déclarent une licence MIT. L’implémentation Smart Thermal Planner est originale. [ha-preheat](https://github.com/Ecronika/ha-preheat) · [Intelligent Heating Pilot](https://github.com/RastaChaum/Intelligent-Heating-Pilot)
- Les données retenues dépendent de la configuration de Recorder, des capteurs et des versions présentes sur chaque instance.
