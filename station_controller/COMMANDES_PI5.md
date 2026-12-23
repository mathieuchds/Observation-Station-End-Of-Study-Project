# Commandes de test sur la Raspberry Pi 5

Les commandes Python se lancent sur `gumapi5` depuis le dossier personnel.

```bash
cd ~
```

## Vérifier le bus et la batterie

| Commande | Résultat attendu |
| --- | --- |
| `python3 -m servomotor_monitoring check` | Les sorties PWM de GPIO12 et GPIO13 sont disponibles. |
| `python3 -m servomotor_monitoring check --addresses` | Affiche l’adresse principale du PCA9685 et les adresses de groupe réellement activées. |
| `python3 -m servomotor_monitoring status --watch` | Affiche le PWM programmé sur les trois sorties. `Ctrl+C` arrête l’affichage. |
| `python3 -m station_controller.battery --samples 10` | Affiche le code brut, la tension mesurée entre A3 et GND, la tension du pack calculée et les seuils. |

Avec le pont 10 kΩ / 4,7 kΩ, le pack vaut environ `A3 × 3,1277`. Le seuil de 7,00 V correspond à 2,2381 V sur A3. En cas de coupure batterie, l’automate affiche la mesure qui a déclenché l’arrêt. Ajouter `--battery-debug` pour afficher aussi les mesures normales.

## Diagnostiquer le MPU6050

```bash
python3 -m servomotor_monitoring.mpu6050_test --probe-only
python3 -m servomotor_monitoring.mpu6050_test --samples 30
```

La première commande lit l’identité aux adresses `0x68` et `0x69`. `WHO_AM_I=0x68` identifie un MPU-6050 et `0x70` un MPU-6500. Le gyroscope conserve une adresse I²C de `0x68` ou `0x69` même si son identifiant est `0x70`. La seconde réveille le capteur et affiche X, Y et Z en degrés par seconde. Au repos, les valeurs doivent rester proches de zéro. En tournant doucement le capteur à la main, regarde quel axe change et dans quel sens. [Registres du MPU-6500](https://res.ameya360.com/91/2A/58/3933E841E38F0B6BA0B9DB69D7_A.pdf)

En cas d’absence de réponse, vérifier VCC, GND, SDA sur GPIO2, SCL sur GPIO3 et le niveau de la broche AD0. AD0 bas sélectionne `0x68` et AD0 haut sélectionne `0x69`. On peut cibler une seule adresse avec `--address 0x69`. Arrêter l’automate avant de demander des mesures X/Y/Z, car le diagnostic et PAN partagent le gyroscope.

### Vérifier la cohabitation sur le bus I²C

Par défaut, le PCA9685 utilise `0x40` et l’adresse de groupe All Call `0x70` au démarrage. Ses trois sous-adresses par défaut sont `0x71`, `0x72` et `0x74`, désactivées à la mise sous tension. Le MPU utilise `0x68` ou `0x69` et l’ADS1115 utilise `0x48`. [Adresses du PCA9685](https://www.nxp.com/docs/en/data-sheet/PCA9685.pdf)

Si le MPU répond seul, couper l’alimentation avant de reconnecter uniquement le côté logique du PCA (`VCC`, `GND`, `SDA`, `SCL`). Laisser `V+` des servos débranché et relancer les deux diagnostics. Si le MPU ne répond plus, vérifier que SDA/SCL restent au niveau haut près de 3,3 V au repos et que les résistances de rappel des modules vont au 3,3 V. Si le problème ne revient qu’avec `V+` rétabli, vérifier la tension et la masse avec l’alimentation des servos connectée.

Pour tester le MPU à `0x69`, placer `AD0` au niveau haut de la logique du module hors tension. Pour changer l’adresse principale du PCA9685, configurer ses broches A0–A5. Sur un module à cavaliers de type Adafruit, fermer le cavalier A0 donne `0x41`. Après ces changements matériels, les commandes correspondantes sont les suivantes. [Sélection d’adresse du MPU-6500](https://product.tdk.com/system/files/dam/doc/product/sensor/mortion-inertial/imu/data_sheet/mpu-6500-datasheet2.pdf) · [Cavaliers du PCA9685 Adafruit](https://learn.adafruit.com/16-channel-pwm-servo-driver/chaining-drivers)

```bash
python3 -m servomotor_monitoring --address 0x41 check --addresses
python3 -m servomotor_monitoring.mpu6050_test --probe-only --address 0x69
python3 -m station_controller.motor_test --pca-address 0x41 --gyro-address 0x69 --speed 30
```

Après le passage de PAN sur GPIO12, refaire son référencement à l’arrêt avec `python3 -m servomotor_monitoring pan-reference ANGLE`. Utiliser l’angle signé réel et adapter `--gyro-address` si le MPU répond à `0x69`.

## Centrer TILT avant le montage

Laisser le palonnier et la tringlerie démontés avant de lancer la commande.

```bash
python3 -m station_controller --center-tilt
```

La commande amorce l’ADS1115 puis vérifie la batterie avec une nouvelle conversion. Elle maintient uniquement TILT à sa consigne de montage de 90° et affiche la largeur programmée sur GPIO13. Monter le palonnier dans l’orientation neutre à cette position. `Ctrl+C` ou `Ctrl+D` désactive les PWM.

Si une impulsion est programmée et que TILT reste immobile, vérifier la tension de son alimentation externe au multimètre et sa masse commune avec la Pi. Le fil de signal doit arriver à GPIO13, broche physique 33.

Pour contrôler le signal à l’oscilloscope, mesurer GPIO13 par rapport à la masse pendant le centrage. La largeur de montage est d’environ 1 292 µs sur une période de 20 ms.

## Initialiser ZOOM seul

```bash
python3 -m station_controller --init-zoom
```

La commande vérifie la batterie et maintient ZOOM à 0°. `Ctrl+C` ou `Ctrl+D` coupe le PWM.

## Référencer PAN puis tester les trois moteurs

Placer PAN au repère physique et l’immobiliser avant de lancer le référencement. Cette commande ne fait pas tourner PAN.

```bash
python3 -m servomotor_monitoring pan-reference
python3 -m station_controller.motor_test --speed 30
```

`--speed` fixe la vitesse cible de PAN en degrés par seconde. PAN démarre à 20 % puis ajuste progressivement la largeur d’impulsion dans la même plage que le test temporisé. Si le gyroscope détecte un sens opposé ou si le départ ne se confirme pas, le diagnostic indique la dernière impulsion relue sur le PCA9685. La vitesse atteignable dépend du montage et de la distance à parcourir. Pour TILT, `--speed` règle la progression des consignes par pas de 2° maximum. ZOOM reçoit directement son angle par défaut. Ajouter `--zoom-speed 30` pour limiter la progression de ses consignes en °/s.

Si le MPU6050 répond à `0x69`, utiliser `python3 -m servomotor_monitoring --gyro-address 0x69 pan-reference` puis `python3 -m station_controller.motor_test --speed 30 --gyro-address 0x69`.

Si le neutre PAN a été mesuré à une autre largeur que 1 500 µs, passer `--pan-neutral-us` au lancement du test ou de l’automate. Par exemple, pour un neutre mesuré à 1 505 µs, utiliser `python3 -m station_controller.motor_test --speed 40 --pan-neutral-us 1505`. Le test d’immobilité avant le départ garde la limite de sécurité active.

Le référencement enregistre l’angle dans `~/.local/state/servomotor_monitoring/pan-1-gpio12.json`. Avec PAN immobile, `pan-reference` enregistre 0°. Si PAN est ailleurs et que son angle signé par rapport au zéro mécanique est connu, passer cet angle explicitement, par exemple `python3 -m servomotor_monitoring pan-reference -25`. Le programme actualise l’angle estimé à chaque mouvement surveillé. En cas de perte de position, vérifier l’angle réel avant de le renseigner, en tenant compte des tours complets et du passage des câbles.

| Saisie suivie d’Entrée | Action |
| --- | --- |
| `0 45` | ZOOM à 45°. Remplacer 45 par l’angle absolu voulu entre 0° et 180°. |
| `1 50` | PAN à +50° par rapport au repère. Depuis zéro, un angle positif tourne dans le sens horaire et un angle négatif dans le sens antihoraire. La plage est de −360° à +360°. |
| `2` | TILT entre 0° et 20° mécaniques (consignes servo 90° et 110°) |

`Ctrl+C` ou `Ctrl+D` arrête le test et désactive les PWM. L’automate v1 accepte aussi `0 <angle>` pour ZOOM via `python3 -m station_controller`.

## Tester la rotation de PAN pendant une durée donnée

```bash
python3 -m servomotor_monitoring.pan_timed_test 0 0.5 20
python3 -m servomotor_monitoring.pan_timed_test 1 0.5 20
```

Les arguments sont le sens (0 antihoraire, 1 horaire), la durée en secondes et la consigne de vitesse en pourcentage. Ce test de banc coupe le PWM à la fin de la durée ou à `Ctrl+C`. Il fonctionne sans gyroscope, sans référencement et sans aucune limite d’angle. Pour reprendre les commandes d’angle après un mouvement temporisé, utiliser `pan-reference` avec la position réelle de PAN. La surveillance batterie est gérée par l’automate.

Pour mesurer les impulsions, débrancher le servo PAN et relier l’oscilloscope à GPIO12 et à la masse. Les deux commandes à 20 % donnent 1 600 µs et 1 400 µs. La commande `python3 -m servomotor_monitoring.pan_timed_test 0 0.5 0 --neutral` donne 1 500 µs avec le neutre par défaut. La période est de 20 ms.

## Revenir aux positions initiales

```bash
python3 -m station_controller --initial-positions
```

La commande vérifie la batterie et ramène PAN à son zéro enregistré. Une fois PAN revenu au repère selon le gyroscope, elle commande TILT à 90° sur GPIO13 et ZOOM à 0° si le PCA9685 est disponible. La batterie reste surveillée jusqu’à `Ctrl+C` ou `Ctrl+D`.

Si la batterie atteint le seuil de 7,0 V en service, l’automate tente un seul retour aux positions d’origine et sort avec le code 2. Une batterie déjà basse au démarrage bloque immédiatement les mouvements.
