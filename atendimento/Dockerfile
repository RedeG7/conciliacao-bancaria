# Sistema de Atendimento (pasta atendimento/): Node 22 + Express + Baileys.
FROM node:22-bookworm-slim

# ffmpeg: converte o áudio gravado na tela para mensagem de voz (OGG/Opus)
RUN apt-get update \
  && apt-get install -y --no-install-recommends ffmpeg \
  && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY package*.json ./
RUN npm install --omit=dev --no-audit --no-fund
COPY . .

# sessões do WhatsApp (uma pasta por conexão) e arquivos das conversas ficam
# no volume /data - sem ele seria preciso ler o QR Code de novo a cada deploy
ENV NODE_ENV=production PORT=3000 DATA_DIR=/data
VOLUME ["/data"]
EXPOSE 3000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD node -e "fetch('http://127.0.0.1:3000/saude').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node", "index.js"]
