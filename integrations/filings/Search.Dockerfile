FROM opensearchproject/opensearch:3.6.0@sha256:b5dd1512af2a99748c942cfbbd7f32162623336b210667d0fc6333c6321f171d
RUN curl -fsSL --retry 3 https://artifacts.opensearch.org/releases/plugins/analysis-nori/3.6.0/analysis-nori-3.6.0.zip -o /tmp/nori.zip \
 && echo 'e8bf1241212c1eaef48a4f1d6252ba8608964019892f5e32078c48c23706c9eb  /tmp/nori.zip' | sha256sum -c - \
 && bin/opensearch-plugin install --batch file:///tmp/nori.zip \
 && rm /tmp/nori.zip
