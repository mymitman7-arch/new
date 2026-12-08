# 대본 → 음성 자동 삽입 영상 생성기

텍스트 대본만 넣으면 **음성(TTS) 생성 → 자막 화면 → 영상 합치기**를 자동으로 해서 MP4를 만듭니다.
문장마다 음성 길이에 맞춰 자막이 바뀌므로 싱크를 따로 맞출 필요가 없습니다.

## 설치

1. Python 3.9 이상
2. ffmpeg 설치 (Windows: `winget install ffmpeg`, Mac: `brew install ffmpeg`)
3. 라이브러리 설치:

```bash
pip install -r requirements.txt
```

## 버튼으로 쓰기 (GUI)

- **Windows**: `실행.bat` 더블클릭
- **Mac**: `실행.command` 더블클릭 (처음엔 우클릭 → 열기)
- 직접 실행: `python gui.py`

화면 구성
- **왼쪽 대본 칸**: 대본을 쓰거나 [열기]로 불러옵니다. 위의 버튼으로 바로 넣을 수 있습니다.
  - `+ 제목` `+ 새 장면` `내 이미지`(파일 선택) `AI 그림`(그릴 내용 입력) `배경색`(색 고르기)
  - 지시문은 파란색, 제목은 빨간색으로 표시되고, 아래에 장면 수와 예상 길이가 나옵니다.
- **오른쪽 설정**: 화면 비율, 저장 위치, 목소리·속도, AI 그림 여부·그림체, 움직임, 배경음악.
- **[영상 만들기]**: 진행 막대와 기록이 표시되고, 끝나면 [결과 영상 열기]로 바로 볼 수 있습니다.
  만드는 도중 [중지]로 멈출 수 있습니다.
- 설정과 마지막 대본은 자동 저장되어 다음에 켜면 그대로 나옵니다.

> Linux에서는 tkinter가 따로 필요할 수 있습니다: `sudo apt install python3-tk`

## exe 파일로 만들기 (Windows)

Python이 없는 PC에서도 더블클릭으로 실행되는 `VideoMaker.exe` 하나를 만듭니다. **Windows PC에서** 진행하세요.

1. Python 설치 (python.org, 설치 첫 화면에서 **"Add python.exe to PATH" 체크**)
2. (권장) ffmpeg 함께 넣기: https://www.gyan.dev/ffmpeg/builds/ 에서 `ffmpeg-release-essentials.zip`을 받아
   압축을 풀고, `bin` 폴더 안의 **`ffmpeg.exe`, `ffprobe.exe`를 이 폴더(gui.py 옆)에 복사**
3. (선택) 아이콘을 쓰려면 `icon.ico` 파일을 이 폴더에 두기
4. **`exe_만들기.bat` 더블클릭** → 1~3분 후 `dist\VideoMaker.exe` 완성

- 2번을 했다면 exe 하나에 ffmpeg까지 들어 있어 **그 파일만 다른 PC에 복사해도 바로 실행**됩니다 (약 120MB).
- 2번을 건너뛰었다면 `ffmpeg.exe`, `ffprobe.exe`를 `VideoMaker.exe` 옆에 두거나 PC에 ffmpeg를 설치해야 합니다.
- 처음 실행할 때 Windows SmartScreen이 "알 수 없는 앱" 경고를 띄울 수 있습니다 → **추가 정보 → 실행**.
  일부 백신이 PyInstaller exe를 잘못 차단하는 경우도 있으니 그때는 예외로 등록하세요.
- exe는 처음 켤 때 압축을 푸느라 5~10초 걸릴 수 있습니다.
- 음성·AI 이미지는 인터넷이 필요합니다.

## 사용법 (명령줄)

```bash
python video_maker.py example/대본.txt -o 결과.mp4
```

결과물: `결과.mp4` (영상) + `결과.srt` (자막 파일, 유튜브 업로드용)

## 대본 쓰는 법

빈 줄로 장면을 나눕니다. 각 장면 안의 문장은 하나씩 자막과 음성으로 나옵니다.

```
# 영상 제목                  ← '#'으로 시작하면 가운데 큰 글씨 제목 화면

[이미지: photos/a.jpg]       ← 이 장면의 배경 이미지 (대본 파일 기준 경로)
첫 문장입니다. 두 번째 문장입니다.

[배경: #1e6b52]              ← 단색 배경
다음 장면입니다.

[그림: 비 오는 창가의 고양이]   ← AI가 이 설명대로 배경 이미지를 생성
세 번째 장면입니다.            ('[그림]'만 쓰면 장면 문장을 보고 자동으로 그림)
```

## AI 장면 이미지 자동 생성

```bash
python video_maker.py example/대본_AI.txt -o 결과.mp4 --auto-images
```

- `--auto-images`: 배경(이미지/색)을 지정하지 않은 **모든 장면**에 AI 이미지를 만듭니다.
  켜지 않아도 `[그림: ...]`을 쓴 장면은 생성됩니다.
- 한국어 대본은 자동으로 영어 그림 프롬프트로 바뀐 뒤 생성됩니다.
- 만든 이미지는 `결과_images/scene_01.png …`에 저장되고, 사용한 프롬프트는 `prompts.txt`에 남습니다.
  **다시 실행하면 저장된 이미지를 재사용**하므로, 마음에 안 드는 장면 파일만 지우고 다시 돌리면
  그 장면만 새로 그립니다. 직접 만든 그림으로 바꿔 넣어도 됩니다.

| 옵션 | 설명 | 기본값 |
|---|---|---|
| `--image-engine` | `pollinations`(무료, 키 불필요) / `openai`(고품질, 유료) | pollinations |
| `--image-style` | 그림체. 예: `"watercolor illustration"`, `"anime style"`, `"3d pixar style"` | 실사풍 사진 |
| `--seed` | 숫자를 바꾸면 다른 그림이 나옴 | 42 |
| `--regen-images` | 저장된 이미지를 무시하고 전부 새로 생성 | 끔 |
| `--image-dir` | 이미지 저장 폴더 | `<결과이름>_images` |

**엔진별 참고**
- **Pollinations (무료)**: 무료는 IP당 약 45초에 1장 제한이 있어, 프로그램이 알아서 기다렸다 이어서 만듭니다
  (장면 10개면 약 7~8분). https://enter.pollinations.ai 에서 키를 받아
  `POLLINATIONS_API_KEY` 환경변수에 넣으면 대기 없이 빨라집니다.
- **OpenAI**: `OPENAI_API_KEY` 환경변수를 설정하고 `--image-engine openai`. 장당 비용이 듭니다.

환경변수 설정 예 (Windows PowerShell: `$env:OPENAI_API_KEY="sk-..."`, Mac/Linux: `export OPENAI_API_KEY=sk-...`)

## 움직이는 효과

기본으로 켜져 있습니다.
- **배경 움직임**: 이미지 장면마다 확대 → 오른쪽 이동 → 축소 → 왼쪽 이동 …을 번갈아 적용합니다 (켄 번스 효과).
  단색 배경 장면은 고정됩니다.
- **장면 전환**: 장면이 바뀔 때 부드럽게 겹쳐지며 넘어갑니다 (크로스페이드).
- **자막 애니메이션**: 자막이 서서히 나타나며 살짝 떠오릅니다.

| 옵션 | 설명 | 기본값 |
|---|---|---|
| `--motion` | `auto` / `zoom`(확대·축소만) / `pan`(좌우 이동만) / `none`(정지) / `zoom_in` `zoom_out` `pan_left` `pan_right` `pan_up` `pan_down` | auto |
| `--motion-strength` | 움직임 크기 (0.08 은은함 ~ 0.3 역동적) | 0.15 |
| `--transition` | 장면 전환 길이(초), 0 = 바로 전환 | 0.6 |
| `--text-fade` | 자막 등장 애니메이션 길이(초), 0 = 즉시 | 0.25 |

렌더링은 PC 성능에 따라 영상 길이의 1~3배 정도 시간이 걸립니다.

## 주요 옵션

| 옵션 | 설명 | 기본값 |
|---|---|---|
| `--format` | `shorts`(9:16) / `landscape`(16:9) / `square`(1:1) | shorts |
| `--voice` | 음성. 여: `ko-KR-SunHiNeural` 남: `ko-KR-InJoonNeural`, `ko-KR-HyunsuNeural` | SunHi |
| `--engine` | `edge`(자연스러움) / `gtts`. edge가 실패하면 자동으로 gtts 사용 | edge |
| `--speed` | 말 속도 배율 (0.5~2.0) | 1.0 |
| `--bgm` | 배경음악 파일 (자동 반복, 끝에서 페이드아웃) | 없음 |
| `--bgm-volume` | 배경음악 볼륨 | 0.12 |
| `--bg-color` | 이미지 없는 장면의 배경색 | #2b4a7a |
| `--font` | 자막 폰트 경로 | 나눔/맑은고딕 자동 탐색 |

예: 가로 영상, 남자 목소리, 조금 빠르게, 배경음악 포함

```bash
python video_maker.py 대본.txt -o out.mp4 --format landscape --voice ko-KR-InJoonNeural --speed 1.1 --bgm music.mp3
```

## 음성 엔진 참고

- **edge-tts**: Microsoft Edge의 무료 신경망 음성. 매우 자연스럽고 API 키가 필요 없음 (인터넷 필요).
- **gTTS**: Google 번역 음성. 다소 기계적이지만 안정적 (인터넷 필요).
