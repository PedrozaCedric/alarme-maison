# Alarme Maison

Alarme simple pour Home Assistant : des modes, des capteurs, des actions et un
code par utilisateur. Une seule entité (`alarm_control_panel.alarme_maison`) et
une carte avec clavier.

## Installation

1. HACS → ⋮ → Dépôts personnalisés → coller
   `https://github.com/PedrozaCedric/alarme-maison`, type **Intégration**.
2. Ouvrir **Alarme Maison** dans HACS → Télécharger, puis redémarrer Home Assistant.
3. Paramètres → Appareils et services → Ajouter une intégration → **Alarme Maison**.
4. Sur la page de l'intégration : **Ajouter un mode ou une zone**, **un code**, **une action**.
5. Tableau de bord → Ajouter une carte → **Alarme Maison** (rien à déclarer dans
   les ressources).

Sans HACS : copier `custom_components/alarme_maison` dans `/config/custom_components/`
à la place des étapes 1 et 2.

```yaml
type: custom:alarme-maison-card
entity: alarm_control_panel.alarme_maison
```

## Capteurs

| Type | Effet | Exemple |
|---|---|---|
| Immédiat | Alarme tout de suite | Fenêtres |
| Temporisé | Laisse le délai d'entrée pour taper le code | Porte d'entrée, détecteurs jusqu'au clavier |
| Toujours surveillé | Alarme même désarmée (réglages généraux) | Fumée, fuite d'eau |

- Une ouverture non fermée fait refuser l'armement ; la carte propose
  **Armer quand même**, et elle est alors ignorée jusqu'à sa fermeture.
- Les ouvertures temporisées sont contrôlées à la fin du délai de sortie.
- Les détecteurs de mouvement ne bloquent jamais l'armement.
- Un capteur qui ne répond pas est affiché sur la carte, mais ne bloque pas.

## Zones

**Ajouter un mode ou une zone** → type **Zone**, autant de fois que voulu : garage,
jardin, atelier… Chaque zone a son nom, son icône, ses capteurs et ses délais, et
s'arme seule ou avec d'autres, depuis la carte.

Dans une automatisation, une zone se désigne par sa clé : `zone_` suivi du nom donné à
la création (`zone_garage`, `zone_abri_de_jardin`). Elle ne change pas si la zone est
renommée, et figure dans l'attribut `modes` de l'entité. Pour Home Assistant, une alarme
dont seules des zones sont armées est dans l'état « Personnalisé ».

## Plusieurs modes à la fois

Sur la carte, toucher plusieurs modes avant de taper le code les arme ensemble. Une
fois l'alarme armée :

- toucher un autre mode l'ajoute ; les modes déjà armés restent actifs pendant son
  délai de sortie ;
- toucher un mode armé le désarme seul ;
- taper le code sans rien choisir désarme tout. C'est obligatoire pendant une alarme.

Si un capteur est dans plusieurs modes armés, le plus strict l'emporte : immédiat avant
temporisé, puis le délai d'entrée le plus court. `mode_nom` et le filtre des actions
suivent le ou les modes qui contiennent le capteur en cause.

Home Assistant n'affiche qu'un état : Absent, sinon Vacances, Nuit, Présent ou
Personnalisé. La liste complète est dans l'attribut `armed_modes` :

```yaml
condition: template
value_template: "{{ 'armed_night' in state_attr('alarm_control_panel.alarme_maison', 'armed_modes') }}"
```

Les commandes standard de Home Assistant (carte Tuile, fenêtre de l'entité, assistants
vocaux) n'arment qu'un mode et remplacent les autres.

## Codes

- Un utilisateur connecté qui a un code ne peut utiliser que le sien.
- Un compte sans code (tablette murale) et les automatisations acceptent tous les codes.
- Réglage **Chacun son code** désactivé : tous les codes marchent partout.
- Après 5 codes faux : blocage de 60 s pour ce compte.
- Les codes sont enregistrés sous forme d'empreinte, pas en clair. Une copie des
  fichiers de Home Assistant permettrait quand même de retrouver un code court.
- Aucun code créé : l'alarme s'arme et se désarme sans code.

## Actions

Variables utilisables : `evenement`, `mode_nom`, `capteur`, `utilisateur`.

```yaml
# Quand : Alarme déclenchée
- action: notify.notify
  data:
    title: "🚨 Alarme"
    message: "{{ capteur }} ({{ mode_nom }})"
- action: siren.turn_on
  target: {entity_id: siren.sonnette}

# Quand : Fin de l'alarme
- action: siren.turn_off
  target: {entity_id: siren.sonnette}
```

À la fin de l'alarme et au désarmement, toute action encore en cours est arrêtée.
Une sirène allumée ne s'éteint pas pour autant : il faut l'action « Fin de l'alarme ».

## Appel des téléphones

Avec [Appel Maison](https://github.com/PedrozaCedric/appel-maison) installé, les
téléphones sonnent dès que l'alarme se déclenche. L'écran affiche le capteur en
cause, le mode et l'heure ; une fois décroché, il l'annonce et propose
**Désarmer** (avec code). Désarmer l'alarme arrête la sonnerie.

- **Rappels** : 3 appels de 60 s par défaut, jusqu'à ce que quelqu'un décroche, puis
  autant vers les **personnes de secours**. Si tout le monde refuse l'appel, on passe
  directement aux secours. Un redémarrage de Home Assistant arrête les rappels.
- **Caméra** : **Ajouter une caméra** sur la page de l'intégration, avec ses capteurs.

Les appels « Alarme Maison… » sont créés automatiquement dans le panneau Appel Maison.
Leurs écrans s'y modifient librement. Les destinataires et la sonnerie se règlent sur
l'appel « Alarme Maison » (la version caméra les reprend) ; les personnes de secours,
dans les réglages d'Alarme Maison.

## Code sous contrainte

Un code marqué ainsi se comporte comme un code normal, mais appelle les personnes de
secours et lance les actions « Code sous contrainte ». Les utilisateurs qui possèdent
un tel code ne sont jamais appelés : il faut donc au moins une autre personne de
secours. Lui donner le même utilisateur et le même nom que le code habituel. L'appel
reste visible dans le journal et l'historique d'Appel Maison.

## Double détection

Deux des **capteurs à confirmer** doivent réagir dans le délai pour déclencher
l'alarme. Un seul lance l'événement « Détection isolée ». S'il en reste moins de deux
en état de marche dans le mode armé, un seul suffit.

## Capteurs muets

Un capteur surveillé `unavailable` depuis plus de 5 min (réglable) est signalé par une
notification dans Home Assistant, sur la carte et par l'événement « Capteur muet ».
Un capteur `unknown` est seulement affiché sur la carte.

## Mode test

**Tester les capteurs**, sur la carte : chaque capteur se coche quand il réagit, sans
sirène ni appel. ⚠️ Les capteurs toujours surveillés (fumée, eau) sont aussi en pause.
Le test s'arrête tout seul après 30 minutes, ou dès qu'on arme.

## Historique

La carte montre la dernière alarme, puis les 10 dernières avec **Tout voir** : capteur
en cause, date, mode et fin. Il est conservé après un redémarrage.

## Dans une automatisation

```yaml
- action: alarme_maison.arm
  target: {entity_id: alarm_control_panel.alarme_maison}
  data:
    mode: [armed_night, armed_custom_bypass]   # ou un seul
    code: !secret code_alarme
    add: true                                  # garde les modes déjà armés
```

`alarme_maison.disarm` accepte aussi `mode`, pour ne désarmer que certains modes.

L'événement `alarme_maison_evenement` est publié à chaque étape.

## Redémarrage

L'état est conservé. Un délai d'entrée échu pendant l'arrêt déclenche l'alarme au retour.
