# Home Hollywood Toolbox — la boîte à outils du réalisateur

*Le cinéma indépendant avec l'IA, sur ton propre ordinateur.*
[English version](README.md)

Tu diriges. La machine tourne. Tu décides de ce qui reste.

`hht` s'installe au-dessus de [ComfyUI](https://github.com/comfyanonymous/ComfyUI) et d'un modèle
image-vers-vidéo comme **Wan 2.2**. Il transforme un simple fichier texte, une ligne par plan, en séquence continue :

1. **Tu écris les plans.** Une ligne = un plan d'environ 5 secondes = une action.
2. **hht les enchaîne.** Chaque plan part de la *dernière image* du plan précédent : la scène coule
   au lieu de sauter. Puis tous les plans sont assemblés en une seule vidéo.
3. **Tu regardes chaque prise** : **garde** (Keep), **refais** (Redo, même action, autre graine)
   ou **variante** (tu tapes une nouvelle action). Les prises gardées vont dans `accepted/`.

Il propose aussi des **familles de plans** (paysage, détail, intimité, dialogue, mouvement, l'œil de la machine),
chacune avec son cadrage par défaut et une route conseillée : ta carte graphique (gratuit, privé)
ou un service en ligne payant (plus rapide, meilleur pour la parole, coûte des crédits).

Et une **skill Claude** : tu *parles* à Claude (« l'aube sur le champ, brume, trois plans »),
il classe, écrit le fichier, vérifie à sec, lance le rendu et t'apporte les prises.

## Ce qu'il faut

- Un PC avec une carte NVIDIA (16 Go de VRAM confortable pour Wan 2.2 14B en fp8 ; 8-12 Go : le modèle 5B).
- [ComfyUI](https://www.comfy.org/download) et les modèles Wan 2.2.
- Python 3.9 ou plus (celui de ComfyUI suffit), aucun paquet en plus.
- ffmpeg (Windows : `winget install Gyan.FFmpeg`).

## Installation

1. **ComfyUI** : installe-le, lance-le (il s'ouvre sur `http://127.0.0.1:8188`). Menu
   **Workflow > Browse Templates > Video > Wan 2.2 14B Image to Video** : ComfyUI indique les modèles
   manquants et propose de les télécharger. Fais un essai à la main : si tu obtiens une vidéo, c'est bon.
2. **La boîte à outils** :
   ```
   git clone https://github.com/hosife/home-hollywood-toolbox.git
   cd home-hollywood-toolbox
   copy hht.config.example.json hht.config.json
   ```
3. **Ton workflow** : dans ComfyUI, **Workflow > Export (API)**, enregistre-le dans
   `workflows/my_wan22_i2v_api.json` (détails dans [workflows/README.md](workflows/README.md), en anglais).
4. **Vérifie** : `python hht.py check`. Tu dois lire `Ready.`

Sous Windows, double-clique sur **`Studio.cmd`** : un petit menu (nouveau plateau, ouvrir un plateau, revoir les prises, vérifier).

## Ta première séquence

```text
# start: aube_depart.png
# setting: a small flower field at the edge of a pine forest, morning mist
# camera: Wide establishing shot, slow lateral tracking
# seed: 301

Mist drifts slowly over the flowers as the first sunlight touches the pines
A light wind moves through the wheat, the mist begins to lift
The sun rises above the forest edge, dew sparkles on the petals
```

Les lignes qui commencent par `#` sont des réglages ; chaque autre ligne est un plan. Écris les actions
en anglais : les modèles le comprennent mieux. Les anciens mots-clés français marchent aussi
(`depart`, `decor`, `cadrage`, `negatif_ajout`).

```
python hht.py render scenes/aube.txt --dry-run    essai à sec : le plan de tournage et les prompts exacts
python hht.py render scenes/aube.txt              tourne
python hht.py review renders/aube_20261208-0930   garde / refais / variante
```

Si ça s'arrête en route, hht affiche la commande exacte pour reprendre au bon plan.

## Les plateaux : le réalisateur écrit, la machine attend

```
python hht.py new-set ep01_aube --family landscape --start aube_depart.png
```

Double-clique sur `sets/ep01_aube/LAUNCH.cmd` : le Bloc-notes s'ouvre, tu remplaces les lignes `___`,
tu enregistres, tu fermes. hht vérifie à sec, demande **Render now? Y/N**, tourne, puis propose la revue.
Un assistant (humain ou IA) prépare toute la technique ; l'écriture de l'action et la décision de tourner restent au réalisateur.

## Familles de plans

`python hht.py families` les liste ; `python hht.py classify "gros plan sur ses mains et la bague"` en propose une.
Modifie [`families.json`](families.json) pour y mettre ta propre grammaire de caméra.

## Notes de terrain (Wan 2.2, carte 16 Go)

- Environ 3 à 4 minutes par plan de 5 s en 848×480.
- Après 3-4 plans enchaînés, le décor dérive : repars d'une image validée.
- Un seul travail à la fois. Si tu fais aussi tourner un LLM local (Ollama), mets `"unload_ollama": true`.

## Usage responsable

Pas de vraies personnes sans leur accord, rien qui vise à tromper, jamais de contenu sexuel impliquant
des mineurs ou des personnes non consentantes. Respecte les licences des modèles et les règles des services en ligne.

Licence MIT.
