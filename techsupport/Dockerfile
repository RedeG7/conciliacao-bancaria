# TechSupportCRM / Suporte RedeG7 (helpdesk vindo do Replit): builda o front
# (Vite) e o servidor (esbuild) e roda o servidor, que tambem serve o front.
FROM node:20-bookworm-slim

WORKDIR /app

# o puppeteer (whatsapp-web.js, caminho antigo) nao baixa o Chrome: o
# WhatsApp usado pelo sistema e o Baileys, que nao precisa de navegador
ENV PUPPETEER_SKIP_DOWNLOAD=true

COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY . .
RUN npm run build

# anexos (uploads/) e sessao do WhatsApp (whatsapp-auth/) ficam no volume
# /data - sem ele seria preciso ler o QR Code de novo a cada deploy. O app
# usa essas pastas ao lado de dist/, por isso os links.
RUN rm -rf uploads whatsapp-auth whatsapp-session \
  && ln -s /data/uploads uploads \
  && ln -s /data/whatsapp-auth whatsapp-auth \
  && ln -s /data/whatsapp-session whatsapp-session \
  && chmod +x docker-entrypoint.sh

ENV NODE_ENV=production
VOLUME ["/data"]
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD node -e "fetch('http://127.0.0.1:5000/').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["./docker-entrypoint.sh"]
