# GLM-5.3 (full) on four GB10 boxes: gr8's published image, pinned by digest, with the recipe's TUNE knob (knobs.sh)
# applied before gr8's own entrypoint. No engine is compiled here: the base image carries the engine for every TP
# width and this recipe runs glm53 at TP=4 (the g6m4 engine binary), the shape the rows in README.md were measured on.
#
#   docker buildx build --platform linux/arm64 -t glm53-4x-spark .      (compose.yaml builds it the same way)
#
# v3.4 pin: stock upstream gr8 v1.7.1 (f73827fd; carries #612, #613, native spark-attic #614/#644 DISPRAM=1, #652,
# #678, #683 GR8_PF_ATTN_FP8, and #688 GR8_COMM_FP8 — zero custom fork needed), digest sha256:cb95647b42d01daec5017adebe724183404de59371f704a724343ec656f08288.
# v2.1 (issue #1, reported by Chuck @adapt-ai-systems): knobs.sh sources conc_lookup.sh next to itself, and
# conc_lookup.sh reads conc.tsv and manifests/ next to itself — all COPYed, or the CONC dial silently dies.
ARG GR8_IMAGE=ghcr.io/kindlingai/gr8@sha256:cb95647b42d01daec5017adebe724183404de59371f704a724343ec656f08288
FROM ${GR8_IMAGE}
COPY knobs.sh entrypoint.sh conc_lookup.sh conc.tsv /opt/glm53-4x/
COPY manifests/ /opt/glm53-4x/manifests/
COPY bin/gr8 /opt/glm53-4x/bin/gr8
ENV PATH=/opt/glm53-4x/bin:$PATH
ENTRYPOINT ["/opt/glm53-4x/entrypoint.sh"]
