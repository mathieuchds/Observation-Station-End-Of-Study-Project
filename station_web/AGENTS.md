# Consignes pour `station_web`

- Garder le serveur Python accessible sur la boucle locale. Conserver le mode `--simulate` indépendant d’I²C.
- Réutiliser le pilote ADS1115 de `station_controller` et le pilote PAN/TILT de `servomotor_monitoring`. Sérialiser les commandes et les mesures ADS. Le pourcentage est une estimation et le blocage dépend de la tension mesurée.
- Respecter les limites PAN et le référencement. Renseigner l’angle réel sans mouvement. Afficher le sens bloqué d’après l’état du pilote. Borner TILT à ±45° autour du centre réglable entre 45° et 135° servo. Le retour à l’orientation de base utilise ce centre et ramène PAN à zéro si son angle est connu.
- Utiliser des pas de 10° pour PAN et de 5° pour TILT. Borner les consignes saisies côté serveur. Grouper les appuis rapprochés, sérialiser les commandes et retirer les répétitions en attente au relâchement.
- Conserver le retour à l’origine sur seuil batterie atteint en service et le blocage après défaut. Tester avec des périphériques simulés.
- Le panneau vidéo reste réservé à l’intégration du flux.
- Depuis ce dossier, régénérer le graphe avec `graphify extract . --code-only` puis `graphify cluster-only .`. Garder le rapport et le graphe disponibles dans `graphify-out/`.
