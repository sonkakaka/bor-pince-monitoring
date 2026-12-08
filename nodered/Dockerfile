FROM nodered/node-red:latest

# A dashboard csomag a képbe kerül, így tiszta klónból is működik
RUN npm install --no-fund --no-update-notifier node-red-dashboard@3.6.6

# A flow a repóból (./nodered/flows.json) töltődik be, lásd docker-compose.yml
ENV FLOWS=/flows/flows.json
