#!/usr/bin/env bash
# Обновить бота (и все копии white label) до свежей версии из GitHub:
#   bash /opt/linkhub/deploy/update.sh
set -euo pipefail
cd /opt/linkhub
# бэкап базы до обновления: на сервере и владельцу в личку бота (если не вышло, обновление всё равно идёт)
.venv/bin/python -m bot.services.backup || echo "бэкап перед обновлением не получился, проверь вручную"
git pull --ff-only
.venv/bin/pip install -q -r requirements.txt
cp deploy/linkhub.service /etc/systemd/system/linkhub.service
cp deploy/linkhub@.service /etc/systemd/system/linkhub@.service
systemctl daemon-reload
# кэш Python от удалённых файлов и пустые папки (например, старые игры): чтобы ничего лишнего не подхватилось
find /opt/linkhub/bot -name __pycache__ -type d -prune -exec rm -rf {} +
find /opt/linkhub/bot -type d -empty -delete
systemctl restart linkhub
# копии клиентов работают на том же коде, перезапускаем и их
for unit in $(systemctl list-units --type=service --state=running --no-legend 'linkhub@*' | awk '{print $1}'); do
    systemctl restart "$unit"
done
# если сайт уже настроен (deploy/site.sh), обновляем и его файлы
if [ -d /var/www/site ]; then
    cp -r /opt/linkhub/site/. /var/www/site/
fi
# защита: сторож, лимиты логов, автозапуск (повторный запуск безопасен)
bash /opt/linkhub/deploy/harden.sh --quiet || echo "harden.sh: не всё получилось, запусти его отдельно"
sleep 2
systemctl --no-pager --lines=5 status linkhub || true
