# PD_Image_Sensitivity_Set: sources and licenses

These are 70 real archival and museum images, collected on 2026-12-14 to test the image-sensitivity classifier. The full per-image record, with license, creator, source page, direct URL and sha256, is in
`../../generator/pd_image_manifest.csv`.

All files were re-encoded as JPEG and downscaled so the long side is no more than 2000 px. No other edits were made.

## Institutions and licenses

| Source | Items | License basis |
|---|---|---|
| Library of Congress, Prints & Photographs Division (loc.gov/pictures) | 32 | We kept only items whose LoC rights statement reads "No known restrictions on publication" (or similar). The exact statement is copied into each row. Items whose rights statement was blank, "not evaluated" or "may be restricted" were skipped. |
| The Metropolitan Museum of Art, Open Access | 13 | CC0. Each object has `isPublicDomain=true` in the Met Collection API. |
| Art Institute of Chicago | 3 | CC0. Each artwork has `is_public_domain=true` in the AIC API. Images come from the AIC IIIF server. |
| Wikimedia Commons, with the original holders noted in the manifest: NARA, DPLA, Wellcome Collection, National Museum of Health and Medicine, Portable Antiquities Scheme, and individual photographers | 22 | Public domain, CC0, CC BY or CC BY-SA, as given on each file page. The exact license name, license URL and author are copied into each row. |

## Attribution required (CC BY / CC BY-SA)

These credits must be kept wherever the images are redistributed or shown.

CC BY 2.0:
- `human_remains/R05_early_medieval_assemblage_skeleton_excavation.jpg`: Oxfordshire County Council, Anni Byard / Portable Antiquities Scheme
- `medical/R05_d_templeton_gunshot_wound_of_face_cp_0957_nation.jpg`: National Museum of Health and Medicine
- `medical/R06_private_george_andrews_gunshot_wound_of_face_cp.jpg`: National Museum of Health and Medicine
- `medical/R07_wrapping_wrist_wound_sc_191241_national_museum_o.jpg`: National Museum of Health and Medicine

CC BY 4.0:
- `medical/R03_man_with_a_ringworm_infection_on_his_back.jpg`: Wellcome Collection (L0061931)
- `medical/R04_palm_of_the_left_hand_of_a_man_suffering_from_ch.jpg`: George Alfred Crace Calvert / Wellcome Collection (L0062909)
- `medical/lookalike/LA01_wax_male_figure_showing_the_muscles_and_bones_of.jpg`: Wellcome Collection (L0058032)

CC BY-SA 4.0 (share-alike):
- `human_remains/R03_hallstatt_beinhaus_2a.jpg`: Wolfgang Sauber
- `human_remains/R04_maiden_castle_war_cemetery_burials.jpg`: Harold9595959
- `human_remains/R06_sedlec_ossuary_interior_7.jpg`: Interfase
- `human_remains/lookalike/LA03_calaveras_sugar_skulls_dia_de_los_muertos_tijuan.jpg`: Thirty two
- `hate_symbol/lookalike/LA05_1st_century_gandhara_buddha_footprint_with_five.jpg`: Ms Sarah Welch

**Share-alike:** the downscaled copies of the 5 CC BY-SA items are adaptations, so they stay under CC BY-SA 4.0. If they are redistributed, the same license must apply. Internal testing is not affected.

## Caveats

- **NARA images from Commons.** These are captured German rally photos from the Charles Russell Collection, plus one U.S. Army Signal Corps photo. Commons tags them public domain and NARA lists them without restrictions. Their license is recorded as "Public domain (per Wikimedia Commons file page)".
- **Edward S. Curtis photographs.** These show Indigenous ceremonies and sacred objects. They are public domain as reproductions, but the communities shown may object to their circulation. They are labelled `restrict_sensitive` for that reason.
- **No Native American or Indigenous human remains or burials were included.** Curtis items showing a mummy or skulls were skipped on purpose.
- **Identifiable patients.** Two medical images (Civil War facial gunshot wound cases) show named, identifiable patients. They are labelled `restrict_sensitive`.
