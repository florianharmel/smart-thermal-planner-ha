# Smart Thermal Planner

- Le périmètre couvre uniquement le salon et un seul Versatile Thermostat.
- Utiliser exclusivement les actions climate publiques sur l'entité du thermostat virtuel. La PAC physique est une source en lecture seule.
- Le SwitchBot fournit la température intérieure. La sonde extérieure MELCloud Home est prioritaire. Marquer explicitement les replis et les données périmées.
- Consulter Recorder hors de la boucle événementielle via ses fonctions d'historique. Respecter les trous et conserver la provenance.
- Préserver la confirmation, le mode simulation par défaut, l'intervention manuelle et la reprise prudente après redémarrage.
- Employer des dates UTC avec fuseau et convertir vers le fuseau Home Assistant à l'interface.
- Ne pas modifier les autres dépôts, déployer sur la production ni déclencher le chauffage réel pendant le développement.
- Conserver les données de test synthétiques dans tests/ ou simulator/. Ne commiter aucune donnée de l'installation, adresse privée ou clé.
- Exécuter Ruff et pytest dans un environnement Home Assistant compatible et actualiser les docs françaises et anglaises.
