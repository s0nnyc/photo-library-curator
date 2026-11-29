# Demo image sources

These redistributable sample images are intentional public test fixtures, not a personal library. They are bundled so the basic demo needs no network access after installation. The project's MIT license covers code; the images retain the terms below.

| Bundled file | Creator / subject | Terms | License evidence |
| --- | --- | --- | --- |
| `assets/cat.png` | Stefan van der Walt, Chelsea the cat | CC0 | [scikit-image cat documentation](https://scikit-image.org/docs/0.25.x/api/skimage.data.html#skimage.data.chelsea) |
| `assets/coffee.png` | Rachel Michetti, courtesy of Pikolo Espresso Bar | CC0 | [scikit-image coffee documentation](https://scikit-image.org/docs/0.25.x/api/skimage.data.html#skimage.data.coffee) |
| `assets/rocket.jpg` | SpaceX, Falcon 9 / DSCOVR launch | Public domain | [scikit-image rocket documentation](https://scikit-image.org/docs/0.25.x/api/skimage.data.html#skimage.data.rocket) |

Downloaded unchanged from the [scikit-image v0.25.2 data directory](https://github.com/scikit-image/scikit-image/tree/v0.25.2/skimage/data): `chelsea.png`, `coffee.png`, and `rocket.jpg`. See also the [CC0 dedication](https://creativecommons.org/publicdomain/zero/1.0/).

`setup_demo.py` creates five disposable media files: two PNG exports of Chelsea with identical pixels but different text metadata, an exact pair of JPEG coffee photos, and the rocket image. Capture dates in the cat and coffee exports are synthetic test values; no GPS is added. Screenshots and the walkthrough use only these images.
