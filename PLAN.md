# GPU Radar
1. Django 5.2, ORM и формы вместо двух отдельных реализаций валидации в CMS и API. SSR с небольшими JS-модулями для навигации, мастера и согласия. SQLite для разработки, PostgreSQL для VPS. Web и периодический worker используют одну схему.
2. Provider 1:1 Integration, Affiliate. Provider и GPUVariant 1:N Offer с уникальным external_id в рамках провайдера. AIModel хранит архитектуру и параметры. Переводы в парных колонках. Article, Deal, Rate, Click, Conversion, SyncRun, Django User/Group/LogEntry. История цен отложена до разрешения на накопление.
3. /ru и /en + offers, compare, providers, gpu, models, guides, deals, tools/{rental-calculator,vram-calculator,gpu-advisor}, информационные страницы. /admin/, /api/, /go/, /health/, sitemap.xml, robots.txt.
4. Расчёты Decimal, ручной CSV и публикация через CMS, фильтры и подбор из того же слоя данных. Далее тесты, проверка интерфейса, Compose, резервное копирование.
## Реестр на старте
Все строки работают вручную. Для каждой программы статус, допустимые запросы, коммерческое использование, логотипы, реклама, выплаты и география не подтверждены. До подключения заполнить карточку интеграции и условия в CMS. Ключи только через окружение.
- P0 Vast.ai https://vast.ai Marketplace GPU https://docs.vast.ai/guides/reference/referral-program
- P0 RunPod https://runpod.io GPU Pods, Serverless https://www.runpod.io/referral-and-affiliate-program
- P0 Novita AI https://novita.ai GPU, AI API https://affiliates.novita.ai/
- P0 Cherry Servers https://www.cherryservers.com GPU и выделенные серверы https://www.cherryservers.com/affiliate
- P0 Massed Compute https://massedcompute.com GPU Cloud https://massedcompute.com/affiliate-program/
- P0 CloudGPU https://cloudgpu.app GPU, AI API https://cloudgpu.app/affiliates
- P1 Selectel https://selectel.ru Облачные и выделенные GPU https://selectel.ru/about/partners-programm/
- P1 Timeweb Cloud https://timeweb.cloud Облачные и выделенные GPU https://timeweb.cloud/partners
- P1 Thunder Compute https://www.thundercompute.one GPU Cloud 
- P2 Hyperstack https://www.hyperstack.cloud GPU Cloud 
- P2 TensorDock https://tensordock.com GPU Cloud 
- P2 Lambda https://lambda.ai GPU Cloud 
- P2 GPU Mart https://www.gpu-mart.com GPU-серверы 
