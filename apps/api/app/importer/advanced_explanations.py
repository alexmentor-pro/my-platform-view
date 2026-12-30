# ruff: noqa: E501  (data table: one line per gap reads better unwrapped)
"""Why each option of every Task 6 gap (ЕГЭ 30–36) is right or wrong (11.12.2026).

One line per gap: "<unit><set><gap> option = why | option = why | …". The options are the ones
left after advanced_fixes.py; the importer checks that every gap has exactly its four options.
The importer joins the four notes in the order the options are shown: «✓ **right** — why. ✗ **wrong** — why.»
and puts them into the choice key's explanations: students see them after the check, teachers in the editor.
"""

_TABLE = """
1A1 disorienting = deeply disorienting — «сильно сбивающий с толку»: прилагательное на -ing описывает сам опыт (experience) | puzzled = на -ed описывает чувства человека, а не опыт: опыт не может быть «озадаченным» | confused = на -ed — чувство человека (I was confused), а нужно описать сам опыт | bewildered = на -ed — состояние человека; опыт был бы bewildering, а не bewildered
1A2 adjustment = a period of adjustment — период привыкания к новой обстановке | correction = исправление ошибки — не про привыкание к новой культуре | amendment = поправка к документу или закону | alteration = переделка вещи (одежды, здания), не привыкание
1A3 unfolds = unfold in stages — «разворачиваться, развиваться постепенно» (о процессе) | opens = open in stages не говорят о процессе | deploys = deploy — развёртывать войска или систему; требует дополнения и не подходит по смыслу | unwraps = unwrap — разворачивать упаковку (подарок)
1A4 realities = the realities of living abroad — реальные стороны, трудности жизни за границей | truths = truths — истины, утверждения; «истины жизни» не «становятся заметными» | facts = facts of living abroad — неестественно; факты не «проявляются» постепенно | actualities = редкое книжное слово, в этом сочетании не употребляется
1A5 toll = take a toll on — устойчивое выражение «сказываться, наносить урон» | cost = cost не сочетается с take … on | price = pay a price, но не take a price on | charge = take charge of — «взять на себя ответственность», другое значение
1A6 picking up = pick up a language — «нахвататься, выучить язык в процессе» | taking in = take in — «впитывать, понимать» информацию или «обманывать»; с языком не говорят | catching up = catch up — «догонять»; catch up on, но не язык | bringing up = bring up — «воспитывать» или «поднимать тему»
1A7 overcome = overcome feelings of isolation — «преодолеть» чувство одиночества | overthrow = свергнуть (правительство, правителя) | overlook = не заметить, упустить из виду | overrun = переполнять, наводнять; превышать (время, бюджет)
1B1 mainstay = the mainstay of — «основа, главная опора» чего-либо | mainland = материк (в отличие от островов) | maintenance = техническое обслуживание, содержание | mainline = магистральная железная дорога; здесь не подходит
1B2 put together = put together an itinerary — «составить» маршрут из частей | set up = set up — основать, наладить (компанию, систему); маршрут не set up | work off = work off — отработать (долг), сбросить (стресс, калории) | draw out = draw out — затянуть (процесс) или вытянуть (информацию)
1B3 driven = be driven by factors — «вызван, обусловлен» факторами | led = be led by — «возглавляться» (людьми); причин не передаёт | pushed = be pushed by — толкать физически; не о причинах | pulled = pull — тянуть; противоположно по смыслу и не о причинах
1B4 accessible = accessible only through — «доступный, достижимый только через» | affordable = по карману; противоречит «expensive charter flights» | achievable = достижимый (о цели), не о месте | admissible = допустимый (о доказательствах в суде)
1B5 exclusive = the exclusive preserve of — «исключительная прерогатива, привилегия» кого-либо | single = single preserve не говорят | solitary = одинокий, уединённый — о человеке или месте | particular = particular preserve не говорят; particular — «особый, конкретный»
1B6 accelerate = the trend will only accelerate — «тенденция будет только ускоряться» | advance = advance — продвигаться вперёд (об армии, науке); с trend неестественно | proceed = proceed — продолжать, приступать (to do); тренд не proceed | enlarge = enlarge — увеличивать (фото, помещение); требует дополнения
1B7 streamlining = streamline a process — «упростить, оптимизировать процесс» | streaming = streaming — потоковая передача (видео, музыки) | strengthening = strengthen — укреплять; укреплять процесс бронирования — бессмыслица | straightening = straighten — выпрямлять (волосы, линию)
2A1 captured = capture the interest — «привлечь, захватить интерес» | seized = seize — схватить, захватить силой; с interest не сочетается | caught = catch someone's interest говорят о мгновенном моменте, не о «long» на протяжении многих лет | taken = take the interest не говорят (take an interest in — «интересоваться»)
2A2 bring = bring nations together — «объединять, сплачивать» | pull = pull together — «собраться с силами», работать сообща; pull nations together неестественно | take = take together не означает объединять | lead = lead together не говорят
2A3 stirs up = stir up emotions — «вызывать, будоражить» чувства | puts up = put up — поднять, разместить, терпеть (put up with) | sets up = set up — основать, устроить | takes up = take up — заняться (хобби), занять (место, время)
2A4 undermine = undermine social bonds — «подрывать, ослаблять» связи | overthrow = свергнуть (власть), не связи | overrule = отменить решение (судья, начальник) | underlie = underlie — лежать в основе; по смыслу противоположно
2A5 attached = significance attached to — устойчивое сочетание «значение, придаваемое чему-либо» | connected = connected to — «связанный с»; со significance не сочетается | related = related to — «относящийся к»; не о придаваемом значении | linked = linked to — «связанный с»; attach significance — фиксированная коллокация
2A6 morale = lift morale — «поднять боевой дух, настроение» | morals = нравственные принципы, мораль | mode = режим, способ | spirit = public spirit — «гражданская сознательность», другое значение
2A7 return = return to the surface — «снова всплывают» (проблемы возвращаются) | turn = turn to — «обратиться к»; turn to the surface — бессмыслица | get = get to the surface — «добраться до поверхности», физическое действие; не передаёт «снова» | go = go to the surface — «идти на поверхность»; не передаёт возвращение
2B1 demanding = mentally demanding — «требующий умственных усилий» | requesting = request — просить; не прилагательное | asking = asking — «спрашивающий» | requiring = requiring требует дополнения (requiring effort)
2B2 encourage = encourage someone to do — «побуждать кого-то сделать» | suggest = suggest someone to do — ошибка; только suggest that / suggest doing | propose = propose someone to do — ошибка; propose doing / propose that | recommend = recommend someone to do — нестандартно; recommend that someone do / recommend doing
2B3 surge = a surge in popularity — «резкий рост популярности» | rush = a rush — спешка, наплыв людей; rush in popularity не говорят | wave = a wave of popularity — «волна», но с in не употребляется | flow = flow — поток, течение; не о росте популярности
2B4 lower = lower stress hormones — «снижать» (переходный глагол) | drop = drop в значении «снижать» — разговорно; с hormones не употребляется | fall = fall — непереходный: «падать» сам; не может иметь дополнения | descend = descend — «спускаться»; непереходный
2B5 glorifies = glorify long working hours — «превозносить, романтизировать» | flatters = flatter — льстить (человеку) | boasts = boast — хвастаться; boast something — «обладать чем-либо», не тот смысл | honours = honour — чествовать, выполнять обязательство; о работе допоздна не говорят
2B6 resistance = an act of resistance — после act of нужно существительное: «акт сопротивления» | resistant = прилагательное: «устойчивый, сопротивляющийся» | resistible = прилагательное: «перед которым можно устоять» | resisted = причастие прошедшего времени, не существительное
2B7 identity = a sense of personal identity — «ощущение своей идентичности, понимание себя» | character = характер; a sense of personal character не говорят | personality = личность, индивидуальность; a sense of personality не говорят | nature = природа, натура; не сочетается с sense of personal
3A1 traction = gain traction — «набирать популярность, поддержку» | friction = трение, разногласия | fraction = доля, дробь | attraction = привлекательность, достопримечательность; gain attraction не говорят
3A2 thereby = thereby reducing — «тем самым сокращая» (вводит следствие с -ing) | otherwise = иначе, в противном случае | moreover = более того (вводит новое предложение, не причастный оборот) | however = однако — противопоставление
3A3 shift = a fundamental shift in how — «коренной сдвиг, перемена» в подходе | transition = transition from … to — переход; с in how неестественно | transfer = перевод, передача (денег, людей) | exchange = обмен
3A4 instead = instead of throwing — «вместо того чтобы выбросить» | apart = apart from — «кроме, помимо» | regardless = regardless of — «несмотря на, независимо от» | irrespective = irrespective of — «независимо от»
3A5 foster = foster a culture — «развивать, взращивать» культуру | raise = raise — поднимать, растить (детей); raise a culture не говорят | feed = кормить | rear = rear — выращивать (детей, животных)
3A6 Nevertheless = противопоставление: после хороших новостей о repair cafés — «тем не менее» многие компании держатся линейной модели | Furthermore = «более того» — добавление в ту же сторону, а здесь контраст | Otherwise = «иначе, в противном случае» — условие, не контраст | Therefore = «поэтому» — следствие, а здесь противопоставление
3A7 accountable = financially accountable for — «финансово ответственный за» | reliable = надёжный | dependable = надёжный, на которого можно положиться | approachable = доступный в общении, приветливый
3B1 staggering = staggering pace — «ошеломляющие темпы» | stammering = заикающийся | shattering = разрушительный, оглушительный (shattering news); с pace не сочетается | scattering = рассеивание, разбрасывание
3B2 background = the natural background rate — научный термин «естественный (фоновый) уровень вымирания» | backstage = за кулисами | backbone = позвоночник, опора | backward = отсталый, обратный
3B3 expansion = expansion of agricultural land — «расширение сельхозугодий» | extension = продление (срока), пристройка | inflation = инфляция | explosion = взрыв
3B4 compounding = compound the problem — «усугублять проблему» | composing = composing — сочинять, составлять | comprising = comprise — состоять из | compensating = compensating — возмещать, компенсировать (for)
3B5 breakthroughs = achieve breakthroughs — «добиться прорывов, успехов» | breakdowns = поломки, срывы | breakouts = побеги (из тюрьмы), вспышки | breakaways = отколовшиеся группы
3B6 Nevertheless = контраст: успехи есть, «тем не менее» общая картина мрачная | Furthermore = добавляет мысль в ту же сторону, а здесь противопоставление | Otherwise = «иначе» — условие | Therefore = «поэтому» — следствие; мрачная картина не вытекает из успехов
3B7 deteriorate = deteriorate — «ухудшаться» (непереходный, подходит без дополнения) | demolish = снести (здание); требует дополнения | devastate = опустошить; требует дополнения | deprive = deprive someone of something — лишать; требует дополнения
4A1 surge = a surge in debt — «резкий рост долга» | lift = подъём, лифт; a lift in debt не говорят | plunge = резкое падение — противоположно по смыслу (alarming рост долга) | drift = медленный дрейф; не «тревожный рост»
4A2 means = live beyond one's means — «жить не по средствам» | limits = live beyond limits не говорят | boundaries = границы; не о деньгах | margins = поля, прибыль; не в этом выражении
4A3 expanded = expand lending portfolios — «расширять кредитные портфели» | stretched = stretch — растягивать; stretch a budget, но не портфель | spread = распространять; spread portfolios неестественно | lengthened = удлинять (во времени, длине)
4A4 apparent = painfully apparent — «болезненно очевидный» | visual = зрительный, визуальный | outspoken = откровенный, прямолинейный — о человеке | explicit = явный, прямо высказанный; не о последствиях
4A5 alarming = particularly alarming is — «особенно тревожно то, что»: -ing описывает явление | alarmed = -ed — чувство человека; доля людей не «встревожена» | worried = чувство человека, а не описание факта | frightened = испуганный — о человеке
4A6 However = «однако»: после тревожных фактов — контраст: не все экономисты так встревожены | Moreover = «более того» — продолжает мысль, а здесь поворот | Therefore = «поэтому» — следствие, а здесь контраст | Consequently = «следовательно» — следствие, а здесь контраст
4A7 itself = not in debt itself — «не в самом долге» | self = self — существительное «я, личность»; не местоимение | only = not in debt only but — порядок слов неверный: not only in debt | solely = solely ставится перед: not solely in debt
4B1 momentum = gain momentum — «набирать обороты» | velocity = скорость (физический термин) | impulse = импульс, порыв | acceleration = ускорение; gain acceleration не говорят
4B2 exclude = exclude companies — «исключать» (не включать в портфель) | dismiss = отклонять (идею), увольнять | refuse = отказываться (от предложения); refuse companies неестественно | deny = отрицать
4B3 trend = a growing trend — «растущая тенденция» | fashion = мода — о стиле одежды, не об инвестициях | craze = повальное увлечение, мимолётное | fad = кратковременная причуда, мода
4B4 compromise = compromise returns — «ставить под угрозу, снижать доходность» | menace = угрожать (обычно о людях); с returns не употребляется | hazard = hazard a guess — «рискнуть предположить»; не тот смысл | corrupt = развращать, искажать (данные); не о доходности
4B5 evidence = the evidence suggests — «данные говорят о том, что» | proof = неисчисляемое доказательство; proof suggests не говорят | testimony = показания свидетеля | verdict = вердикт, решение суда
4B6 Nevertheless = контраст: данные хорошие, «тем не менее» скептики предупреждают | Furthermore = «более того» — добавление, а здесь поворот к критике | Otherwise = «иначе» — условие | Consequently = «следовательно» — предупреждение скептиков не вытекает из хороших данных
4B7 rebrand = rebrand companies — «провести ребрендинг, переименовать» без реальных изменений | rebound = отскочить, восстановиться (непереходный) | reshape = изменить форму; противоречит смыслу «вместо реальных изменений» | reform = реформировать, исправить — противоположно по смыслу
5A1 hotly = hotly debated — устойчивое сочетание «горячо обсуждаемый» | warmly = warmly — тепло, радушно (warmly welcomed); не о спорах | boldly = смело, дерзко; с debated не сочетается | deeply = deeply — глубоко (deeply concerned); deeply debated не говорят
5A2 disconnect = a disconnect between — «разрыв, несоответствие» между образом и реальностью | dissent = несогласие, инакомыслие (с властью, мнением) | dispute = спор, конфликт между сторонами | distinction = различие, разграничение; dangerous distinction — бессмыслица
5A3 susceptible = susceptible to pressures — «подверженный, восприимчивый к» | liable = liable to + глагол (liable to change) или «юридически ответственный»; liable to pressures не говорят | inclined = inclined to do — «склонный делать»; не к давлению | disposed = disposed to do — «расположенный сделать»
5A4 particularly = particularly among teenagers — «особенно среди подростков» | namely = «а именно» — уточняет перечнем, не выделяет группу | partially = частично | peculiarly = странно, своеобразно
5A5 condition = condition users into — «приучать, вырабатывать рефлекс» (как у Павлова) | tutor = давать частные уроки | educate = обучать, просвещать; educate into compulsive engagement — бессмыслица | instruct = давать указания, обучать
5A6 Although = Although + придаточное: «хотя некоторые платформы ввели…» — уступка | Despite = despite + существительное или -ing, а не полное предложение с подлежащим | Unless = «если не» — условие, а здесь уступка | Because = «потому что» — причина, а скептики сомневаются вопреки нововведениям
5A7 deflect = deflect pressure — «отвести, отразить давление» | reflect = отражать (свет), размышлять | refract = преломлять (свет) | reject = отвергать (предложение); давление не «отвергают»
5B1 accuse = accuse someone of doing — «обвинять кого-то в чём-то» (именно с of) | charge = charge someone with — обвинять официально (с with, не of) | blame = blame someone for — винить за (с for) | condemn = condemn someone for — осуждать за (с for)
5B2 fuelled = fuel scepticism — «подпитывать, разжигать» недоверие | powered = powered by — работающий на (энергии, двигателе) | charged = заряженный; charged by scandals неестественно | flared = flare (up) — вспыхнуть; непереходный, пассива нет
5B3 declined = turnout has declined — «снизилась» (непереходный, без дополнения) | reduced = reduce — переходный: «снижать что-то»; turnout has reduced — ошибка | lowered = lower — переходный; нужно дополнение | minimised = minimise — свести к минимуму; переходный
5B4 ground = gain ground — «набирать силу, завоёвывать позиции» | soil = почва; в этом выражении не употребляется | land = земля, суша; gain land — захватить территорию буквально | floor = пол, этаж; take the floor — взять слово
5B5 facilitating = facilitate the spread — «облегчать, способствовать распространению» | lending = lend — одалживать; lend support to — с предлогом | letting = let требует let something + глагол (let it spread) | admitting = признавать, впускать
5B6 overhaul = a fundamental overhaul — «полная перестройка, капитальный пересмотр» | overview = обзор | overtake = обгонять; глагол, а нужно существительное | overlook = упустить из виду; глагол
5B7 account = hold someone to account — «привлекать к ответственности» | responsibility = hold to responsibility не говорят; take responsibility | duty = долг, обязанность; hold to duty не говорят | obligation = обязательство; hold to obligation не говорят
6A1 strained = strained relationship — «напряжённые отношения» | stretched = растянутый; о бюджете (stretched budget), не об отношениях | tensile = прочный на разрыв — технический термин о материалах | tightened = затянутый, ужесточённый (о правилах)
6A2 proportion = a significant proportion of the population — «значительная доля» населения | amount = amount — с неисчисляемыми (amount of money), не о людях | quantity = количество предметов; о людях не говорят | volume = объём
6A3 simply = cannot be simply attributed to — «нельзя просто объяснить» | barely = едва; cannot be barely — двойное отрицание | purposely = намеренно; по смыслу не подходит | hardly = едва ли; cannot be hardly — двойное отрицание
6A4 aggravated = aggravate the problem — «усугубить проблему» | deteriorated = deteriorate — ухудшаться (непереходный), дополнение the problem невозможно | exaggerated = преувеличить | aggregated = собрать в единое целое, суммировать
6A5 subjected = be subjected to scrutiny — «подвергаться пристальному вниманию» | objected = object to — возражать; пассив невозможен | rejected = отвергнутый; rejected to — ошибка | committed = committed to — «преданный чему-то»; не о scrutiny
6A6 Furthermore = «более того»: добавляет ещё одну причину недоверия — собственную вину учёных | Whereas = «тогда как» — союз, соединяет два придаточных, не ставится с запятой в начале предложения | Therefore = «поэтому» — вина учёных не вытекает из предыдущего | Otherwise = «иначе» — условие
6A7 itself = the establishment … itself — «само научное сообщество»; establishment — единственное число | themselves = множественное число; establishment — единственное | oneself = безличное «себя» (one should …) | himself = о человеке мужского пола
6B1 technological = technological innovation — «технологические инновации» (прилагательное) | technician = техник — существительное о человеке | mechanic = механик — существительное | technique = техника, приём — существительное
6B2 harmless = a seemingly harmless development — «на вид безобидная разработка», которая потом становится опасной | worthless = ничего не стоящий | powerless = бессильный | meaningless = бессмысленный
6B3 evolve = evolve into — «перерасти, развиться в» | revolve = вращаться (around) | involve = вовлекать; involve into — ошибка | dissolve = растворяться (into tears — «расплакаться»); не о технологии
6B4 liability = legal liability — «юридическая ответственность» | ability = способность | reliability = надёжность | availability = доступность, наличие
6B5 unprecedented = unprecedented power — «беспрецедентная, небывалая власть» | unnoticed = незамеченный | unrelated = не связанный | unprepared = неподготовленный — о человеке
6B6 inadequate = woefully inadequate — «совершенно недостаточный» | inaccurate = неточный | inattentive = невнимательный — о человеке | inevitable = неизбежный
6B7 oversight = international oversight — «надзор, контроль» | overlook = упустить из виду — глагол | outcome = результат | outline = набросок, план
7A1 raged = the debate has raged on — «спор бушует» | lasted = last on — ошибка; lasted for decades без on | raced = race — мчаться | extended = extend on — ошибка
7A2 undermined = undermine the value — «подорвать ценность» | underlined = подчеркнуть | undertaken = undertake — предпринять; не о ценности | underwent = undergo — подвергнуться; форма прошедшего, не причастие
7A3 distinguish = distinguish between — «различать» | separate = separate between — ошибка; separate A from B | divide = divide between — делить между; не «различать» | isolate = изолировать
7A4 however = «однако»: сторонники считают иначе, чем критики | moreover = «более того» — добавление, а здесь противопоставление | therefore = «поэтому» — следствие | otherwise = «иначе»
7A5 dispute = beyond dispute — «бесспорно, вне всяких сомнений» | control = beyond control — «вне контроля»; не о бесспорности | reach = beyond reach — «недосягаемый» | repair = beyond repair — «не подлежит ремонту»
7A6 pressure = under pressure to do — «под давлением, вынужден сделать» | stress = under stress — «в состоянии стресса»; under stress to do не говорят | strain = under strain — «под нагрузкой»; to do не присоединяет | tension = напряжённость; under tension to do не говорят
7A7 fall = fall behind — «отстать» | lose = lose behind — ошибка | miss = miss behind — ошибка | fail = fail behind — ошибка
7B1 expansion = the rapid expansion of — «быстрое распространение, рост» | extent = масштаб, степень | increase = increase in — с предлогом in, не of | enlargement = увеличение размера (фото, здания)
7B2 dismissed = dismiss the trend — «отмахнуться, не принять всерьёз» | refused = refuse the trend — неестественно; refuse — отказаться от предложения | denied = отрицать | deprived = deprive someone of — лишать
7B3 reluctant = the most reluctant institutions — «самые несговорчивые, неохотно идущие на перемены» | reliant = зависимый (on) | relevant = актуальный, имеющий отношение | reluctance = существительное «неохота»; нужно прилагательное
7B4 enabled = enable someone to do — «позволять, давать возможность» | admitted = admit — признавать, принимать (в вуз); admit someone to do — ошибка | granted = grant someone something — предоставлять; grant to do — ошибка | provided = provide someone with — обеспечивать; provide to do — ошибка
7B5 replicate = replicate the benefits — «воспроизвести, повторить» | repeat = повторить действие; не о воспроизведении условий | repay = вернуть долг | restore = восстановить утраченное
7B6 interaction = direct interaction with — «непосредственное общение, взаимодействие с» | interference = вмешательство, помехи | intersection = перекрёсток, пересечение | interruption = прерывание, помеха
7B7 blended = blended learning — термин «смешанное обучение» | melted = расплавленный | combined = combined learning — не термин; «combined … combining» — повтор | merged = объединённый (о компаниях); не термин
8A1 embedded = deeply embedded in — «прочно укоренившийся в» | implanted = имплантированный (медицина) | installed = установленный (программа, оборудование) | inserted = вставленный
8A2 hijacked = hijack a term — «присвоить, перехватить» и использовать в своих целях | highlighted = выделенный, подчёркнутый | heightened = усиленный | stolen = украденный; steal a term как «перехватить смысл» не говорят
8A3 erosion = erosion of the term — «размывание» смысла | decline = упадок; decline of a term неестественно | collapse = обрушение, крах | destruction = разрушение
8A4 endured = endure risk — «подвергаться риску, терпеть опасность» | overtook = overtake — обгонять | underwent = undergo — подвергаться (операции, изменениям); undergo risk не говорят | overcame = overcome — преодолеть; overcome risk to uncover — неестественно
8A5 Despite = despite + существительное: despite attempts — «несмотря на попытки» | Although = although + полное предложение с глаголом | Whereas = whereas + предложение; «тогда как» — сравнение | Unless = «если не» — условие
8A6 decline = trust continues to decline — «доверие продолжает падать» (непереходный) | reduce = reduce — переходный: снижать что-то | deny = отрицать | lower = lower — переходный: снижать что-то
8A7 engage = engage with audiences — «взаимодействовать с аудиторией» | involve = involve with — ошибка; involve audiences (без with) | participate = participate in — участвовать в | interfere = interfere with — мешать, вмешиваться
8B1 fraught = a fraught relationship — «напряжённые, проблемные отношения» | tender = нежный | tight = тесный, близкий — противоречит «distrusting» | rigid = жёсткий, негибкий
8B2 played = play a role — «играть роль» | taken = take a role — взять на себя роль; с vital и in holding не употребляется | served = serve a role — редко; serve a purpose | held = hold a role — занимать должность
8B3 undetected = go undetected — «остаться незамеченным, нераскрытым» | invisible = go invisible не говорят | unseated = смещённый с должности | hidden = go hidden не говорят; remain hidden
8B4 blurred = blur the boundaries — «размыть границы» | blurted = blurt out — «выпалить» | bleached = отбеленный | blasted = взорванный
8B5 broadcast = broadcast messages — «транслировать, распространять» | broaden = расширять; broaden messages to the public — бессмыслица | scatter = разбрасывать | broach = broach a subject — «затронуть тему»
8B6 scrutiny = avoid scrutiny — «избежать пристального внимания, проверки» | inscription = надпись | observation = наблюдение; avoid the observation не говорят | rescue = спасение
8B7 relevant = remain relevant — «оставаться актуальным» | relieved = испытавший облегчение | reliant = зависимый (on) | reluctant = неохотный (to do)
9A1 conscious = environmentally conscious — «экологически сознательный» | awake = бодрствующий, не спящий | mindless = бездумный — противоположно по смыслу | alert = бдительный, настороже; environmentally alert не говорят
9A2 relied = rely on — «полагаться, зависеть от» | deployed = deploy — размещать, задействовать; deploy on — ошибка | consisted = consist of — состоять из; consist on — ошибка | trusted = trust (без on) или trust in; trusted on — ошибка
9A3 ensure = ensure (that) food is fresher — «гарантировать, обеспечивать» | assure = assure someone that — «заверять кого-то»; нужен человек | confirm = подтверждать уже известное | endure = выносить, терпеть
9A4 however = Critics, however, point out — «однако критики отмечают» — противопоставление | moreover = «более того» — добавление, а здесь контраст | therefore = «поэтому» — следствие | consequently = «следовательно» — следствие
9A5 premium = come at a premium — «стоить дороже обычного» | surplus = излишек | margin = наценка, прибыль; come at a margin не говорят | markup = наценка; come at a markup не говорят
9A6 reach = beyond the reach of — «недоступный для» | scope = beyond the scope of — «за рамками» (темы, работы) | range = диапазон; beyond the range of — о расстоянии, частоте | extent = степень, масштаб
9A7 rather = rather than — «а не, вместо того чтобы» | other = other than — «кроме», не «а не» | sooner = sooner than — «раньше чем»; would sooner — «скорее бы» | better = better than — «лучше чем»; по смыслу не подходит
9B1 grown = the appetite has grown — «вырос» (непереходный) | raised = raise — переходный: «поднимать что-то» | arisen = arise — возникать (о проблеме, вопросе) | lifted = lift — переходный: «поднимать что-то»
9B2 confined = confined to — «ограниченный, существовавший только в» | conferred = confer — присуждать (степень, звание) | confounded = сбитый с толку | bound = bound to — «обязан», «непременно»: bound to happen; не «ограничен»
9B3 role = play a role — «играть роль» | post = должность, пост | function = функция; play a function не говорят | duty = долг, обязанность; play a duty не говорят
9B4 inspired = inspire someone to do — «вдохновлять кого-то сделать» | inspected = проверять, осматривать | insisted = insist on doing; insist someone to do — ошибка | instilled = instil something in someone — «прививать»; instil someone to do — ошибка
9B5 Despite = despite + существительное: despite the growing interest — «несмотря на растущий интерес» | Although = although + полное предложение с глаголом | However = «однако» — наречие, не ставится перед существительным как предлог | Nevertheless = «тем не менее» — наречие, не предлог
9B6 rely = rely on — «полагаться, зависеть от» | deduce = делать вывод | consist = consist of — состоять из; consist on — ошибка | learn = учиться; learn on — ошибка
9B7 increasingly = becoming increasingly rare — «становится всё более редким» | progressive = прилагательное, а перед прилагательным rare нужно наречие | gradually = gradually becoming rare — да, но becoming gradually rare — неестественный порядок | steadily = steadily becoming rare — да, но becoming steadily rare — неестественно
10A1 raged = the debate has raged for decades — «спор бушует десятилетиями» | erupted = erupt — разовое событие: вспыхнуть; не длится for decades | blazed = blaze — пылать (огонь) | detonated = взорвать (бомбу)
10A2 resonance = emotional resonance — «эмоциональный отклик» | echo = эхо; emotional echo не говорят | vibration = вибрация | tremor = дрожь, толчок
10A3 compelling = as compelling as — «такой же захватывающий, убедительный» | compulsory = обязательный | compelled = вынужденный | compliant = послушный, соответствующий правилам
10A4 distinguishes = distinguish A from B — «отличать одно от другого» | discriminates = discriminate against — дискриминировать; discriminate between — различать (без дополнения it) | divides = divide A from B — «разделять», но не «отличать по природе» | detaches = detach — отсоединять (физически)
10A5 adopts = adopt a position — «занимать позицию» | receives = получать | admits = admit — признавать; admit a position не говорят | absorbs = впитывать, поглощать
10A6 wields = wield influence — «обладать влиянием, пользоваться им» | handles = handle — справляться с; handle influence не говорят | grips = крепко держать | clutches = судорожно сжимать
10A7 combined = cinema and music combined — «вместе взятые» | attached = прикреплённый | assembled = собранный | accumulated = накопленный
10B1 altered = fundamentally altered the way — «коренным образом изменила» | converted = convert into — превращать во что-то; convert the way не говорят | exchanged = обменять | switched = переключить
10B2 gained = gain acceptance — «получить признание» | taken = take acceptance не говорят | made = make acceptance не говорят | seized = захватить силой
10B3 volume = the sheer volume of content — «огромный объём» (content — неисчисляемое) | sum = сумма (денег) | number = number of — с исчисляемыми во множественном числе; content неисчисляемое | figure = цифра
10B4 contend = contend that — «утверждать, настаивать» | compete = соревноваться | quarrel = ссориться | challenge = challenge that — ошибка; challenge something — «оспаривать»
10B5 profound = a profound impact — «глубокое, сильное влияние» | thorough = тщательный | absolute = абсолютный; absolute impact не говорят | dense = плотный
10B6 forced = be forced to do — «быть вынужденным» | demanded = demand — требовать; be demanded to do — ошибка | compiled = составленный (список) | imposed = imposed on — навязанный; be imposed to do — ошибка
10B7 coexist = coexist — «сосуществовать» (противопоставлено compete) | coincide = совпадать (по времени) | corrode = разъедать, ржаветь | correspond = переписываться, соответствовать
11A1 traction = gain traction — «набирать популярность, поддержку» | friction = трение, разногласия | fraction = доля, дробь | attraction = привлекательность; gain attraction не говорят
11A2 attach = attach importance to — «придавать значение» | connect = connect to — соединять; connect importance не говорят | link = link to — связывать | bind = связывать, обязывать
11A3 capitalise on = capitalise on a shift — «воспользоваться, извлечь выгоду» | dispose of = избавиться от | account for = объяснить, составлять (долю) | consist of = состоять из
11A4 Yet = «однако, и всё же» — противопоставление: работодатели меняют названия, но скептики считают это косметикой | Moreover = «более того» — добавление | Consequently = «следовательно» — следствие | Similarly = «аналогично» — сходство
11A5 carries out = carry out tasks — «выполнять задания» | brings about = вызывать, приводить к | turns out = оказываться | sets out = отправляться; излагать (план)
11A6 stems = stem from — «происходить, проистекать из» | grounds = ground — обосновывать; ground from не говорят | rises = rise from — «подниматься из», не о причине | steps = step from — шагнуть из
11A7 make = make a difference — «изменить что-то к лучшему, иметь значение» | do = do a difference — ошибка | create = create a difference — «создать различие», другое значение | cause = вызвать; cause a difference — неестественно
11B1 raised = raise questions — «поднимать вопросы» | lifted = поднимать физически | heightened = усиливать | elevated = повышать (уровень, положение)
11B2 adapted = adapt to doing — «приспособиться к» | contrasted = contrast with — противопоставлять | transformed = transform into — превращаться в; transform to — ошибка | adopted = adopt — перенимать; adopt to — ошибка
11B3 sceptical = sceptical about — «скептически настроенный» | neglectful = небрежный; neglectful of | reluctant = reluctant to do — «неохотно делающий»; reluctant about — нестандартно | hostile = hostile to — «враждебный к»; hostile about — ошибка
11B4 approach = the most effective approach — «подход» | manner = манера, способ поведения | fashion = мода; in a fashion — «каким-то образом» | matter = дело, вопрос
11B5 imposed = impose mandates — «вводить, навязывать требования» | exposed = раскрыть, подвергнуть | complied = comply with — подчиняться; переходным не бывает | exercised = exercise — осуществлять (право, власть)
11B6 resistance = face resistance from — «встретить сопротивление со стороны» | objection = objection — обычно objections (мн. ч.) to something; face objection from — неестественно | complaint = complaint — исчисляемое: нужен артикль или мн. ч. | protection = защита
11B7 surrender = surrender autonomy — «отказаться, уступить» свободу | surround = окружать | relieve = облегчать (боль), сменять | withdraw = отозвать, снять (деньги); withdraw autonomy — о власти, а не о сотрудниках
12A1 abating = show no sign of abating — устойчивое «не ослабевает» | abiding = abide — соблюдать (by), терпеть | abetting = abet — подстрекать | quitting = quit — бросать; show no sign of quitting — о человеке
12A2 scoffed = scoff at — «насмехаться» | scuffed = scuff — поцарапать, шаркать | scolded = scold — ругать; scold at — ошибка | scorned = scorn — презирать; переходный, без at
12A3 resonates = resonate with — «находить отклик у» | vibrates = вибрировать | echoes = echo — повторять; echo with — «наполняться звуком» | bounces = отскакивать
12A4 Consequently = «следовательно»: популярность выросла — поэтому цены взлетели | Furthermore = «более того» — добавление, а здесь следствие | Nevertheless = «тем не менее» — контраст, а здесь следствие | Similarly = «аналогично» — сходство
12A5 reach = beyond the reach of — «недоступный для» | grasp = beyond the grasp of — «за пределами понимания» | hold = hold — хватка; beyond the hold не говорят | touch = beyond the touch не говорят
12A6 fill = fill the gap — «заполнить нишу, пробел» | clog = засорять | brace = подготовиться (brace for) | seal = запечатать; seal the gap — заделать щель буквально
12A7 mimic = mimic the originals — «подражать, имитировать» | mock = высмеивать | forge = подделывать (подпись, документы) — незаконно | fake = подделывать, притворяться
12B1 sparked = spark a debate — «вызвать спор» | fired = выстрелить, уволить | ignored = проигнорировать | blazed = пылать
12B2 acknowledge = acknowledge the need — «признать необходимость» | assure = заверять (кого-то) | assume = предполагать, брать на себя | abandon = отказаться — противоположно по смыслу
12B3 bridge = bridge the gap — «преодолеть разрыв» | cross = пересечь; cross the gap — физически | link = связать; link the gap не говорят | join = соединить; join the gap не говорят
12B4 Despite = despite + существительное: despite the increasing availability — «несмотря на» | Although = although + полное предложение с глаголом | However = «однако» — наречие, не предлог | Furthermore = «более того» — наречие, не предлог
12B5 scope = the scope of the problem — «масштаб проблемы» | view = вид, взгляд | sight = зрение, зрелище | vision = видение, зрение
12B6 end = end up in — «оказаться в итоге где-то» | halt = остановиться; halt up — ошибка | close = close up — закрываться | stop = stop up — затыкать (отверстие)
12B7 bring = bring about change — «вызвать, осуществить перемены» | make = make about — ошибка; make a change (без about) | do = do about — «предпринять» (what to do about); не в этом значении | carry = carry out — «выполнять»; carry about не говорят
"""


def _explanations() -> dict[str, dict[str, str]]:
    table = {}
    for line in _TABLE.strip().splitlines():
        code, rest = line.split(" ", 1)
        notes = {}
        for part in rest.split(" | "):
            option, why = part.split(" = ", 1)
            notes[option.strip()] = why.strip()
        table[code] = notes
    return table


# "1A1" → {option: why}
EXPLANATIONS = _explanations()
