# Запуск и проверка сервиса

[Вернуться к проекту](../README.md) · [Описание API](api.md) · [Релиз](https://github.com/Horison35/Data-Science/releases/tag/retail-v1.0)

## 1. Получение образа

Выберите один из двух способов. Требуется работающий Docker с поддержкой Linux-контейнеров. Поддерживаются `linux/amd64` и `linux/arm64`.

**Из Docker Hub**

```sh
docker pull horizonkv/retail-recommender:model-v1
```

**Из файла без подключения к сети**

Скачайте [retail-recommender-v1.tar](https://github.com/Horison35/Data-Science/releases/download/retail-v1.0/retail-recommender-v1.tar) из Assets или перейдите в каталог с этим файлом в комплекте для проверки. Распаковывать TAR вручную не нужно.

```sh
docker load -i retail-recommender-v1.tar
```

Если скачаны все три файла релиза, проверьте контрольные суммы из их каталога. В macOS используйте `shasum -a 256 -c SHA256SUMS`, в Linux — `sha256sum -c SHA256SUMS`. В PowerShell командой `Get-FileHash retail-recommender-v1.tar -Algorithm SHA256` получите хеш архива и сравните с соответствующей строкой.

## 2. Запуск и проверка

```sh
docker run --rm -d --name retail-rec -p 127.0.0.1:8090:8000 horizonkv/retail-recommender:model-v1
```

Порт 8090 привязан к локальному компьютеру. Если он занят, измените 8090 в команде и адресах. Через несколько секунд проверьте следующие ссылки в браузере.

| Запрос | Ожидаемый результат |
|---|---|
| [Готовность](http://127.0.0.1:8090/health) | `status=ok`, `model=intent`, дата расчёта 18 сентября 2015 года |
| [Посетитель с историей](http://127.0.0.1:8090/recommend?visitorid=257597&k=5) | `personalized`, пять товаров, первый — 355908 |
| [Новый посетитель](http://127.0.0.1:8090/recommend?visitorid=99999999&k=5) | `popular`, пять товаров, первый — 17114 |
| [Ошибочный лимит](http://127.0.0.1:8090/recommend?visitorid=1&k=21) | HTTP 400 и JSON с описанием допустимого диапазона |
| [Запрос после ошибки](http://127.0.0.1:8090/recommend?visitorid=0) | HTTP 200 и десять товаров |
| [Метрики](http://127.0.0.1:8090/metrics) | Счётчики и время обработки в формате Prometheus |

Из папки проекта можно выполнить автоматическую проверку работающего API. Нужна только стандартная библиотека Python 3.

```sh
python3 tests/smoke.py http://127.0.0.1:8090
docker logs retail-rec
docker stop retail-rec
```

Скрипт проверяет точные ответы, ошибки 400, 404 и 405, отправляет 100 запросов в восемь потоков и читает метрики. [Результаты проверки обеих архитектур](../results/docker-check.txt). Если контейнер завершился при запуске, повторите `docker run` без `--rm -d`, чтобы увидеть сообщения запуска.

## 3. Архитектура

Обучение и публикация разделены. [train.py](../train.py) строит модель по истории, [recommender.py](../recommender.py) рассчитывает подборки. [export.py](../export.py) для каждого ID вычисляет первые 20 позиций. Экспорт проверяет длину, уникальность, наличие и исключение предыдущих покупок. На выборке ID он сверяет ответы для четырёх значений k с моделью.

В контейнере работает Waitress с четырьмя потоками и приложением Flask от непривилегированного пользователя. При запуске [Snapshot](../service/snapshot.py) проверяет SHA-256 и размер файла, затем открывает его через `mmap`. Строка из 81 байта хранит признак персонализации и 20 целочисленных ID товаров. Запрос читает первые k позиций по ID. Неизвестный ID получает глобальную подборку. Сервис отвечает без отдельной базы данных. Docker проверяет `/health`. При обновлении данных нужна новая версия подборок.

Идентификатор опубликованного манифеста Docker Hub

```text
sha256:4c2cebaefe57d651eafde8bd6c38170848487f22d6e19cd5cdd4ed05e4eb9c31
```

## 4. Повторное обучение и локальная сборка

Выполняйте команды из папки `Retail Recommender`. Скачайте четыре CSV по ссылкам в [описании данных](research.md) в подкаталог `data/`. Проверено на Python 3.14 и macOS с 8 ГБ ОЗУ. Для установки зависимостей требуется сеть.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python train.py --data data
python export.py
python -m unittest discover -s tests -v
docker build -t retail-rec:local service
docker run --rm -d --name retail-local -p 127.0.0.1:8090:8000 retail-rec:local
curl --retry 5 --retry-connrefused "http://127.0.0.1:8090/health"
python tests/smoke.py http://127.0.0.1:8090
docker stop retail-local
```

Перед проверкой дождитесь ответа `/health`. В PowerShell для активации используйте `.venv\Scripts\Activate.ps1`. Для запуска без Docker после экспорта выполните `waitress-serve --listen=127.0.0.1:8090 --threads=4 --call service.app:create_app`.

Скрипт обучения записывает новые отчёты в `reports/` и внутренние индексы в `model/`. Эталонные отчёты остаются в [results/](../results/README.md). Экспорт создаёт `service/snapshot/`. Даты в коде соответствуют учебным CSV. Ноутбук можно открыть в Jupyter с созданным окружением. Для своих результатов он использует отдельный каталог `reproduction/`.

Для повторной сборки единого TAR требуется Docker с поддержкой хранения нескольких платформ, например Docker Desktop с хранилищем containerd. После экспорта выполните

```sh
docker buildx build --platform linux/amd64,linux/arm64 --provenance=false --load -t retail-rec:multi service
docker save -o retail-local.tar retail-rec:multi
```
