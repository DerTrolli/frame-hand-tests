# Credits and third-party notices

Trolli Tools stands on other people's work. This file names every project we build on, what we use it for, and its
licence. Full licence texts are in [`LICENSES/`](LICENSES). Checked on 2026-12-18; each row links the page it was
checked against.

Our own code in this repository is MIT (`LICENSE`). **Not everything Trolli Tools installs is MIT**: Frame Cord and
the eye-tracking fork are GPL-3.0 and live in their own repositories. The installer only downloads and runs separate
programs; it does not mix their code.

## What Trolli Tools is made from

| Part of Trolli Tools | Built on | By | Licence | What we did |
|---|---|---|---|---|
| Hand tracking add-ons (hand driver, 3D hands fix, touch, gaze aim) | [UmeFrame](https://github.com/Minty245/UmeFrame) | Minty and Lumince | [MIT](https://github.com/Minty245/UmeFrame/blob/main/LICENSE), Copyright (c) 2026 UmeFrame contributors | Changes in the [fork](https://github.com/DerTrolli/trolli-hand-tracking), plus `gaze/umeframe/` and `touch/umeframe/` here. The driver and hand-view files in `trolli-tools/payloads/` are UmeFrame built with these patches. |
| Gaze select (eye tracker reader) | [Frametop](https://github.com/DeeJanuz/frametop) | DeeJanuz | [MIT](https://github.com/DeeJanuz/frametop/blob/main/LICENSE), Copyright (c) 2026 DeeJanuz | The layout of the eye tracker's shared file and the head-plus-gaze beam idea (`gaze/eyemmap.py`). |
| Frame Cord (Discord), separate repository [frame-cord](https://github.com/DerTrolli/frame-cord) | [Vesktop](https://github.com/Vencord/Vesktop) with Vencord and venmic | Vendicated and contributors | GPL-3.0-or-later (venmic: MPL-2.0) | A patch queue on Vesktop. Frame Cord itself is GPL-3.0. |
| Eye calibration, separate repository [Babble-Frame-Runtime](https://github.com/DerTrolli/Babble-Frame-Runtime) | [Babble Frame Runtime](https://github.com/Project-Babble/Babble-Frame-Runtime) | Project Babble | GPL-3.0 | A fork with per-eye gaze and eyelid calibration. Stays GPL-3.0. |

## Libraries inside the files we ship

| Library | Where | Licence | Text |
|---|---|---|---|
| [OpenVR SDK](https://github.com/ValveSoftware/openvr) (Valve) | Gaze, touch and tab programs; UmeFrame driver | BSD-3-Clause, Copyright (c) 2015, Valve Corporation | `LICENSES/OpenVR-BSD-3-Clause.txt` |
| [ONNX Runtime](https://github.com/microsoft/onnxruntime) (Microsoft) | UmeFrame tracker and bench | MIT | `LICENSES/ONNXRuntime-MIT.txt` |
| [ncnn](https://github.com/Tencent/ncnn) (Tencent) | UmeFrame tracker and bench | BSD-3-Clause | `LICENSES/ncnn-BSD-3-Clause.txt` |
| [Inter](https://github.com/rsms/inter) font | Every Trolli Tools screen | SIL Open Font License 1.1 | `recorder/handrec/fonts/OFL.txt` |
| [Vosk](https://github.com/alphacep/vosk-api) and the small English model | Voice commands in the recording app kit (downloaded when the kit is built) | Apache-2.0 ([model list](https://alphacephei.com/vosk/models)) | `LICENSES/Vosk-Apache-2.0.txt` |

## Models and voices

| Thing | Licence | How we use it |
|---|---|---|
| [UmeTrack](https://github.com/facebookresearch/UmeTrack) hand pose models (Meta) | CC BY-NC 4.0, non-commercial | **Never included here or in any download of ours.** UmeFrame builds them on your own PC. Anything trained from them stays non-commercial. |
| MediaPipe hand models (Google) | Apache-2.0 | Fetched by UmeFrame; used offline in `train/autolabel.py`. Not redistributed by us. |
| [OWLv2](https://huggingface.co/google/owlv2-large-patch14-ensemble) (Google) | Apache-2.0 | Offline teacher that draws hand boxes on our own recordings (`train/owl_label.py`). Our hand finder is trained on those boxes and our own recordings only. |
| [Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M), voice bm_fable | Apache-2.0 | English prompts are rendered to sound files on the PC and shipped in the recording app kit. |
| [Piper voice de_DE-thorsten-high](https://huggingface.co/rhasspy/piper-voices/blob/v1.0.0/de/de_DE/thorsten/high/MODEL_CARD) | Dataset CC0 ([Thorsten-Voice](https://github.com/thorstenMueller/Thorsten-Voice), Thorsten Müller) | German prompts, rendered on the PC. |

## Rules we keep

- Original names stay visible: the hand tracking is "UmeFrame with our patches", not a new invention.
- Each component keeps its upstream licence. Nothing GPL is copied into this MIT repository, and nothing from
  Baballonia (which has a non-commercial licence of its own) is copied anywhere.
- No UmeTrack model, recording, calibration file or serial number is ever committed or put in a download.
- A new dependency gets a row here, with a link, before it ships.

## Not affiliated

Trolli Tools is a personal project. It is not affiliated with or endorsed by Valve, Discord, Meta, Project Babble,
Vencord or the UmeFrame authors. Product names are used only to say what the tools work with.
