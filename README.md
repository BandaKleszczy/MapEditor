# Battles2 Map Editor
Quick GUI tool for editing map paths/water and packing a .jet archive.

### Requirements
- thin_ice/ folder in the working directory
- One .png file and the scene JSON file (thin_ice.scene.json) in the working directory so the .jet output can be built from them (any PNG image size works; resized automatically)

### Usage
- Open the app, load your scene JSON and PNG image (any resolution is fine).
- Edit Sent Path, Natural Path, or Water Areas on the canvas. Don't delete water areas if you don't use them on the map - move their points outside the map bounds instead to avoid issues.
- Click Build & Pack .JET to update textures/scene and generate map_thin_ice_lrg_med_sml_793e80af6ee73e76d932363296a8fe67.jet.
- While in the main menu in-game, replace the game's .jet file with the newly generated one, then load the map.
