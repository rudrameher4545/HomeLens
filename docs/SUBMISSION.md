# HomeLens

The main README includes the demo video, timed walkthrough, setup commands, and screenshots. [Demo and setup](../README.md#90-second-demo)

**Original photos are never modified.** HomeLens indexes folders in place on your host device. Hosting requires macOS on Apple Silicon. Local edits produce a separate JPEG copy.

> Claude dimaag hai, photos kabhi nahi dekhta.

Claude turns a typed request like “2023 mein Goa mein maa ke saath hasti hui photos” into search filters. It receives only the submitted sentence. HomeLens resolves the name, finds smiles on detected faces, checks the date and place, and reads the local index. When you request an album story, Claude receives only the date range, approximate place names, named people and photo count shown in the approval screen. Review the proposed title and story before saving them.

Core ML runs both MobileCLIP encoders on your host device for searches like “sunset”, “birthday cake” and “dog”. The offline map uses GPS from the photo's EXIF data, and Memories surfaces photos from the same calendar day in previous years. Local editing is the default. ChatGPT photo export requires a separate opt-in.

## Demo

1. Open **Search → Scenes** and search for a subject in the local library. Open **Map** and pick a pin, then open **Memories** for **On this day**.
2. Open a photo, choose **Edit photo**, adjust brightness and download a separate JPEG.
3. For the optional online portion, configure the Anthropic key on your host device. Open **Ask Claude**, send the Hinglish Goa query and review the resolved filters. Add a named face called **Maa** to a geotagged, smiling photo from Goa in 2023 for this example.
4. Open an album, choose **Draft album story**, review the metadata, generate the draft and save edits to the album.

## Measured results

| Check | Result |
|---|---|
| Apple M4, 413 demo files | 29.8 s scan, 20.9 s face indexing and 2.1 s scene and expression indexing. 411 valid photos and two intentionally corrupt files. |
| Apple M4, 50,000 synthetic image rows | 0.67 ms p95 for the first 200-item gallery page, 113.6 ms p95 to rank 50,000 synthetic scene vectors. |
| Face clustering, 120 photos of 10 LFW identities | 90.5% pairwise F1. Precision 100%, recall 82.6%, and 109 faces clustered. |
| Offline Chrome demo | 0 non-loopback page requests and 0 external Python socket or DNS events. |

The bulk file demo includes 400 generated JPEGs. The 50,000-row query test uses synthetic metadata and embeddings. A 50,000-photo file-index run on an M2 MacBook Air remains unmeasured. The pairwise LFW result applies to this small fixture.

[Benchmark method and raw results](BENCHMARKS.md) · [Offline network screenshot](evidence/offline-network.png) · [Recorded request log](evidence/offline-network.json)

## Development tools

The repository includes a Claude Code launch configuration. Git history credits Claude Opus 5.5 on the original scanner and file safety tests, gallery and people APIs, face recognition, and the Android wrapper. The later discovery update added MobileCLIP search, maps, memories, and the opt-in text workflows powered by the Anthropic Messages API. [Core scanner](https://github.com/rudrameher4545/HomeLens/commit/fc02aee) · [Gallery and recognition](https://github.com/rudrameher4545/HomeLens/commit/12f3592) · [Android wrapper](https://github.com/rudrameher4545/HomeLens/commit/4a82d8d)

## Data and model credits

- Offline world outlines from [Natural Earth](https://www.naturalearthdata.com/about/terms-of-use/), public domain.
- Approximate place lookup from [GeoNames](https://www.geonames.org/export/), [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The bundled data retains city, administrative region and country labels from the December 9, 2026 snapshot. The lookup uses nearby cities within roughly 75 km.
- Scene encoders from [Apple MobileCLIP](https://huggingface.co/apple/coreml-mobileclip). Tokenizer vocabulary and byte-pair merges from [OpenAI CLIP](https://github.com/openai/CLIP).
- README captures use Rachel Michetti’s CC0 coffee photo from the [scikit-image sample library](https://scikit-image.org/docs/stable/api/skimage.data.html#skimage.data.coffee) and the repository’s demo fixtures. Demo GPS coordinates were added for the walkthrough.
- The clustering sample uses [Labeled Faces in the Wild](https://scikit-learn.org/stable/modules/generated/sklearn.datasets.fetch_lfw_people.html). The evidence contains aggregate results.
