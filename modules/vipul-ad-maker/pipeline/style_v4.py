"""Copied from gen_ads_v4.py (CSS, EXTRA, CSS2, BG) so the pipeline does not depend on the old script."""

CSS = """
      @font-face { font-family: "Segoe UI Black"; src: url("assets/fonts/seguibl.ttf") format("truetype"); font-weight: 400; }
      :root { --teal: #0e3b43; --teal2: #17606b; --saffron: #ff8a1f; --coral: #f2542d; --sun: #ffc94d; --cream: #fff4e6; --green: #25d366;
        --black: "Segoe UI Black", "Segoe UI", sans-serif; --serif: Georgia, "Times New Roman", serif; }
      * { margin: 0; padding: 0; box-sizing: border-box; }
      html, body { width: 1080px; height: 1920px; overflow: hidden; background: var(--teal); }
      #root { position: relative; width: 1080px; height: 1920px; overflow: hidden; background: var(--teal); font-family: "Segoe UI", sans-serif; color: var(--cream); }
      .scene { position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; overflow: hidden; }
      .cover { position: absolute; left: 0; top: 0; width: 1080px; height: 1920px; object-fit: cover; }
      .w { display: inline-block; white-space: pre; opacity: 0; }
      .hl { color: var(--coral); font-family: var(--black); }
      .kick, .kick .w { font-family: var(--serif); font-style: italic; font-weight: 700; }
      .big { font-family: var(--black); text-transform: uppercase; letter-spacing: -0.02em; line-height: 0.95; }
      .center { position: absolute; left: 0; width: 1080px; text-align: center; }
      .pill { position: absolute; left: 90px; width: 900px; height: 150px; border-radius: 75px; background: var(--cream); color: var(--teal); display: flex; align-items: center; gap: 28px; padding: 0 44px; font-weight: 700; opacity: 0; }
      .pill svg { width: 78px; height: 78px; flex: none; }
      #wipe { position: absolute; left: -400px; top: -200px; width: 380px; height: 2400px; transform: skewX(-12deg); background: var(--cream); opacity: 0; }
      #draft { position: absolute; left: 40px; top: 36px; font-size: 22px; padding: 6px 16px; border-radius: 16px; background: rgba(14, 59, 67, 0.88); color: #fff4e6; z-index: 50; }
"""

EXTRA = """
      .foot { font-family: var(--serif); font-style: italic; font-weight: 700; color: var(--cream); font-size: 64px; }
      .chatwrap { position: absolute; inset: 0; background: #ece5dd; }
      .chead { position: absolute; left: 0; top: 0; width: 540px; height: 130px; background: #075e54; color: #fff; }
      .chead .av { position: absolute; left: 24px; top: 62px; width: 56px; height: 56px; border-radius: 50%; background: #25d366; color: #fff; font: 700 30px/56px "Segoe UI"; text-align: center; }
      .chead .nm { position: absolute; left: 96px; top: 66px; font: 700 30px "Segoe UI"; }
      .msgs { position: absolute; left: 0; top: 150px; width: 540px; display: flex; flex-direction: column; gap: 16px; padding: 0 18px; }
      .msg { max-width: 400px; padding: 12px 16px; border-radius: 16px; font: 400 25px/33px "Segoe UI"; color: #1b1b1b; opacity: 0; }
      .msg.me { align-self: flex-end; background: #dcf8c6; border-top-right-radius: 4px; }
      .msg.biz { align-self: flex-start; background: #fff; border-top-left-radius: 4px; }
      .illus { position: absolute; left: 0; bottom: 18px; width: 540px; text-align: center; font: 600 22px "Segoe UI"; color: #6b6b6b; }
      .hline { position: absolute; left: 0; width: 1080px; text-align: center; }
"""

CSS2 = """
      .hook .shade, #root .shade { position: absolute; inset: 0; background: linear-gradient(180deg, rgba(14,59,67,0.1) 0%, rgba(14,59,67,0.45) 38%, rgba(14,59,67,0.98) 62%); }
      .tint { position: absolute; inset: 0; background: var(--saffron); mix-blend-mode: soft-light; opacity: 0.55; }
      .rays { position: absolute; left: -560px; top: 40px; width: 2200px; height: 2200px; border-radius: 50%;
        background: repeating-conic-gradient(from 0deg, rgba(255, 244, 230, 0.16) 0deg 9deg, rgba(255, 244, 230, 0) 9deg 20deg);
        -webkit-mask-image: radial-gradient(circle, #000 0%, #000 35%, transparent 70%); mask-image: radial-gradient(circle, #000 0%, #000 35%, transparent 70%); }
      .circle { position: absolute; left: 160px; width: 760px; height: 760px; border-radius: 50%; overflow: hidden; border: 14px solid var(--cream); box-shadow: 0 30px 80px rgba(80, 20, 0, 0.35); }
      .circle img { width: 100%; height: 100%; object-fit: cover; }
      .blob { position: absolute; left: -260px; top: 900px; width: 900px; height: 900px; border-radius: 50%; background: radial-gradient(circle, rgba(255, 138, 31, 0.25), rgba(255, 138, 31, 0) 68%); }
      .plogo { position: absolute; left: 503px; top: 120px; height: 96px; }
      .phone3 { position: absolute; left: 254px; top: 700px; width: 572px; height: 1152px; }
      .phone3 .frame { position: absolute; inset: 0; border-radius: 72px; background: var(--teal); border: 3px solid #2d7480; box-shadow: 0 50px 90px rgba(14, 59, 67, 0.35); }
      .phone3 .screen { position: absolute; left: 16px; top: 16px; width: 540px; height: 1120px; border-radius: 56px; overflow: hidden; background: #f4eee7; }
      .phone3 .notch { position: absolute; left: 197px; top: 14px; width: 146px; height: 36px; border-radius: 18px; background: #000; z-index: 3; }
      .pg { position: absolute; left: 0; top: 0; width: 540px; }
      .card { position: absolute; left: 100px; top: 190px; width: 880px; height: 590px; border-radius: 56px; overflow: hidden; border: 8px solid var(--saffron); }
      .card img { width: 100%; height: 100%; object-fit: cover; object-position: 50% 30%; }
      .elogo { position: absolute; left: 450px; top: 820px; width: 180px; opacity: 0; }
      .esub { top: 1070px; font-size: 40px; color: var(--cream); opacity: 0; }
      .btn { position: absolute; left: 100px; top: 1180px; width: 880px; height: 130px; border-radius: 65px; background: var(--green); color: #06301f; font-size: 50px; font-weight: 800; line-height: 130px; text-align: center; opacity: 0; box-shadow: 0 18px 0 rgba(0, 90, 40, 0.35); }
      .enum { top: 1400px; font-size: 40px; color: var(--cream); opacity: 0; }
"""

BG = {'hook': '', 'circle': 'background: linear-gradient(160deg, var(--saffron) 0%, var(--coral) 100%);', 'phone': 'background: var(--cream);', 'chat': 'background: var(--cream);', 'pills': 'background: linear-gradient(180deg, var(--teal) 0%, #082a30 100%);', 'end': 'background: radial-gradient(circle at 50% 78%, rgba(255,138,31,0.55) 0%, rgba(255,138,31,0) 55%), linear-gradient(180deg, #0e3b43 0%, #082a30 100%);'}
