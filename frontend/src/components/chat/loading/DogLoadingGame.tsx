// DogLoadingGame.tsx
import { useCallback, useEffect, useRef, useState } from "react";
import type { KeyboardEvent } from "react";
import dogRunSrc from "../../../assets/sprites/run.png";
import dogDieSrc from "../../../assets/sprites/die.png";
import jumpSoundSrc from "../../../assets/sprites/jump.mp3";

type DogLoadingGameProps = {
  active: boolean;
  title?: string;
  subtitle?: string;
};

const DEFAULT_GAME_WIDTH = 400;
const MIN_GAME_WIDTH = 260;
const GAME_HEIGHT = 180;
const GROUND_Y = 132;

const DOG_X = 70;
const DOG_RENDER_WIDTH = 64;
const DOG_RENDER_HEIGHT = 64;
const DOG_GROUND_OFFSET = -7;

const SPRITE_FRAME_WIDTH = 32;
const SPRITE_FRAME_HEIGHT = 32;

const RUN_FRAME_COUNT = 4;
const DIE_FRAME_COUNT = 2;

const OBSTACLE_WIDTH = 24;

type Obstacle = {
  x: number;
  height: number;
  width: number;
};

export default function DogLoadingGame({
  active,
  title = "도면을 분석하는 중입니다...",
  subtitle = "Space를 짧게 또는 길게 눌러 점프 높이를 조절할 수 있습니다.",
}: DogLoadingGameProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapperRef = useRef<HTMLDivElement | null>(null);

  const runImageRef = useRef<HTMLImageElement | null>(null);
  const dieImageRef = useRef<HTMLImageElement | null>(null);
  const jumpAudioRef = useRef<HTMLAudioElement | null>(null);

  const frameRef = useRef<number | null>(null);
  const resizeTimerRef = useRef<number | null>(null);
  const lastTimeRef = useRef<number>(0);

  const [gameWidth, setGameWidth] = useState(DEFAULT_GAME_WIDTH);

  const dogYRef = useRef(GROUND_Y - DOG_RENDER_HEIGHT - DOG_GROUND_OFFSET);
  const velocityYRef = useRef(0);
  const isJumpingRef = useRef(false);

  const obstaclesRef = useRef<Obstacle[]>([
    {
      x: DEFAULT_GAME_WIDTH + 120,
      height: 42,
      width: OBSTACLE_WIDTH,
    },
  ]);

  const speedRef = useRef(300);
  const scoreRef = useRef(0);

  const jumpChargeRef = useRef(0);
  const jumpPressedRef = useRef(false);

  const [score, setScore] = useState(0);
  const [gameOver, setGameOver] = useState(false);
  const gameOverRef = useRef(false);

  const gameWidthRef = useRef(DEFAULT_GAME_WIDTH);

  const getDogGroundY = () => GROUND_Y - DOG_RENDER_HEIGHT - DOG_GROUND_OFFSET;

  const makeObstacles = useCallback((startX: number): Obstacle[] => {
    const pattern = Math.random();

    if (pattern > 0.72) {
      return [
        { x: startX, height: 42, width: OBSTACLE_WIDTH },
        { x: startX + 54, height: 42, width: OBSTACLE_WIDTH },
      ];
    }

    if (pattern > 0.42) {
      return [{ x: startX, height: 68, width: OBSTACLE_WIDTH }];
    }

    return [{ x: startX, height: 42, width: OBSTACLE_WIDTH }];
  }, []);

  const resetGame = useCallback(() => {
    dogYRef.current = getDogGroundY();
    velocityYRef.current = 0;
    isJumpingRef.current = false;

    obstaclesRef.current = makeObstacles(gameWidthRef.current + 120);

    speedRef.current = 300;
    scoreRef.current = 0;

    jumpChargeRef.current = 0;
    jumpPressedRef.current = false;

    setScore(0);
    setGameOver(false);
    gameOverRef.current = false;
  }, [makeObstacles]);

  const playJumpSound = () => {
    const audio = jumpAudioRef.current;
    if (!audio) return;

    audio.currentTime = 0;
    audio.play().catch(() => {});
  };

  const jump = useCallback(() => {
    if (!active) return;

    if (gameOverRef.current) {
      resetGame();
      return;
    }

    if (!isJumpingRef.current) {
      const charge = Math.min(jumpChargeRef.current, 1);

      const jumpPower = -390 - charge * 310;

      velocityYRef.current = jumpPower;
      isJumpingRef.current = true;

      playJumpSound();
    }

    jumpChargeRef.current = 0;
  }, [active, resetGame]);

  const drawFallbackDog = (
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    isDown: boolean
  ) => {
    ctx.save();
    ctx.fillStyle = isDown ? "#8b7355" : "#b08954";
    ctx.fillRect(x + 12, y + 28, 38, 22);
    ctx.fillRect(x + 40, y + 18, 18, 18);
    ctx.fillRect(x + 8, y + 46, 10, 14);
    ctx.fillRect(x + 38, y + 46, 10, 14);
    ctx.fillStyle = "#d6b476";
    ctx.fillRect(x + 46, y + 22, 4, 4);
    ctx.restore();
  };

  const drawDog = (
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number,
    time: number
  ) => {
    ctx.imageSmoothingEnabled = false;

    if (gameOverRef.current) {
      const image = dieImageRef.current;
      if (!image || !image.complete || image.naturalWidth === 0) {
        drawFallbackDog(ctx, x, y, true);
        return;
      }

      const frame = Math.floor(time / 180) % DIE_FRAME_COUNT;

      ctx.drawImage(
        image,
        frame * SPRITE_FRAME_WIDTH,
        0,
        SPRITE_FRAME_WIDTH,
        SPRITE_FRAME_HEIGHT,
        x,
        y,
        DOG_RENDER_WIDTH,
        DOG_RENDER_HEIGHT
      );

      return;
    }

    const image = runImageRef.current;
    if (!image || !image.complete || image.naturalWidth === 0) {
      drawFallbackDog(ctx, x, y, false);
      return;
    }

    const frame = Math.floor(time / 90) % RUN_FRAME_COUNT;

    ctx.drawImage(
      image,
      frame * SPRITE_FRAME_WIDTH,
      0,
      SPRITE_FRAME_WIDTH,
      SPRITE_FRAME_HEIGHT,
      x,
      y,
      DOG_RENDER_WIDTH,
      DOG_RENDER_HEIGHT
    );
  };

  const drawObstacle = (
    ctx: CanvasRenderingContext2D,
    x: number,
    height: number
  ) => {
    const y = GROUND_Y - height;

    ctx.save();
    ctx.fillStyle = "#9ca3af";

    if (height >= 60) {
      ctx.fillRect(x + 8, y, 8, height);
      ctx.fillRect(x + 2, y + 12, 20, 10);
      ctx.fillRect(x + 5, y + height - 6, 14, 6);
    } else {
      ctx.fillRect(x + 8, y, 8, height);
      ctx.fillRect(x + 4, y + 10, 16, 8);
      ctx.fillRect(x + 2, y + 20, 5, 12);
      ctx.fillRect(x + 17, y + 20, 5, 12);
      ctx.fillRect(x + 5, y + height - 5, 14, 5);
    }

    ctx.restore();
  };

  const drawCloud = (ctx: CanvasRenderingContext2D, x: number, y: number) => {
    ctx.save();
    ctx.strokeStyle = "rgba(156, 163, 175, 0.55)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(x, y + 16);
    ctx.lineTo(x + 20, y + 16);
    ctx.quadraticCurveTo(x + 25, y, x + 42, y + 8);
    ctx.quadraticCurveTo(x + 58, y + 2, x + 68, y + 16);
    ctx.lineTo(x + 92, y + 16);
    ctx.stroke();
    ctx.restore();
  };

  const drawGround = (
    ctx: CanvasRenderingContext2D,
    time: number,
    width: number
  ) => {
    ctx.save();

    ctx.strokeStyle = "rgba(209, 213, 219, 0.75)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(0, GROUND_Y);
    ctx.lineTo(width, GROUND_Y);
    ctx.stroke();

    ctx.fillStyle = "rgba(209, 213, 219, 0.55)";
    const offset = (time / 20) % 28;

    for (let i = -offset; i < width; i += 28) {
      ctx.fillRect(i, GROUND_Y + 13, 4, 3);
    }

    ctx.restore();
  };

  const checkCollision = () => {
    const dogLeft = DOG_X + 18;
    const dogRight = DOG_X + DOG_RENDER_WIDTH - 12;
    const dogTop = dogYRef.current + 20;
    const dogBottom = dogYRef.current + DOG_RENDER_HEIGHT - 8;

    return obstaclesRef.current.some((obstacle) => {
      const obstacleLeft = obstacle.x;
      const obstacleRight = obstacle.x + obstacle.width;
      const obstacleTop = GROUND_Y - obstacle.height;
      const obstacleBottom = GROUND_Y;

      return (
        dogRight > obstacleLeft &&
        dogLeft < obstacleRight &&
        dogBottom > obstacleTop &&
        dogTop < obstacleBottom
      );
    });
  };

  const render = useCallback(
    (time: number) => {
      const canvas = canvasRef.current;
      const ctx = canvas?.getContext("2d");
      const width = gameWidthRef.current;

      if (!canvas || !ctx || !active) return;

      if (!lastTimeRef.current) lastTimeRef.current = time;

      const delta = Math.min((time - lastTimeRef.current) / 1000, 0.033);
      lastTimeRef.current = time;

      ctx.clearRect(0, 0, width, GAME_HEIGHT);

      ctx.fillStyle = "rgba(209, 213, 219, 0.5)";
      ctx.fillRect(width * 0.14, 28, 3, 3);
      ctx.fillRect(width * 0.36, 55, 3, 3);
      ctx.fillRect(width * 0.54, 24, 3, 3);
      ctx.fillRect(width * 0.7, 50, 3, 3);
      ctx.fillRect(width * 0.9, 34, 3, 3);

      drawCloud(ctx, Math.max(width - 120, 10), 36);
      drawGround(ctx, time, width);

      if (!gameOverRef.current) {
        if (jumpPressedRef.current && !isJumpingRef.current) {
          jumpChargeRef.current = Math.min(
            jumpChargeRef.current + delta * 2.4,
            1
          );
        }

        velocityYRef.current += 1550 * delta;
        dogYRef.current += velocityYRef.current * delta;

        if (dogYRef.current >= getDogGroundY()) {
          dogYRef.current = getDogGroundY();
          velocityYRef.current = 0;
          isJumpingRef.current = false;
        }

        obstaclesRef.current = obstaclesRef.current.map((obstacle) => ({
          ...obstacle,
          x: obstacle.x - speedRef.current * delta,
        }));

        const allPassed = obstaclesRef.current.every(
          (obstacle) => obstacle.x < -obstacle.width
        );

        if (allPassed) {
          const startX = width + 80 + Math.random() * 150;
          obstaclesRef.current = makeObstacles(startX);

          scoreRef.current += 1;
          speedRef.current = Math.min(speedRef.current + 20, 760);
          setScore(scoreRef.current);
        }

        if (checkCollision()) {
          gameOverRef.current = true;
          setGameOver(true);
        }
      }

      drawDog(ctx, DOG_X, dogYRef.current, time);

      obstaclesRef.current.forEach((obstacle) => {
        drawObstacle(ctx, obstacle.x, obstacle.height);
      });

      if (!gameOverRef.current && jumpPressedRef.current && !isJumpingRef.current) {
        ctx.save();
        ctx.fillStyle = "rgba(148, 163, 184, 0.35)";
        ctx.fillRect(DOG_X, GROUND_Y + 26, 54, 5);

        ctx.fillStyle = "rgba(226, 232, 240, 0.8)";
        ctx.fillRect(DOG_X, GROUND_Y + 26, 54 * jumpChargeRef.current, 5);
        ctx.restore();
      }

      ctx.fillStyle = "rgba(229, 231, 235, 0.9)";
      ctx.font = "14px monospace";
      ctx.fillText(
        `SCORE ${scoreRef.current}`,
        Math.max(width - 110, DOG_X + DOG_RENDER_WIDTH + 8),
        20
      );

      if (gameOverRef.current) {
        ctx.fillStyle = "rgba(0, 0, 0, 0.45)";
        ctx.fillRect(0, 0, width, GAME_HEIGHT);

        ctx.fillStyle = "#e5e7eb";
        ctx.font = "20px sans-serif";
        ctx.textAlign = "center";
        ctx.fillText("충돌했습니다", width / 2, GAME_HEIGHT * 0.42);

        ctx.font = "14px sans-serif";
        ctx.fillStyle = "#9ca3af";
        ctx.fillText(
          "Space를 누르면 다시 시작합니다",
          width / 2,
          GAME_HEIGHT * 0.62
        );

        ctx.textAlign = "start";
      }
    },
    [active, makeObstacles]
  );

  useEffect(() => {
    const updateSize = () => {
      const wrapper = wrapperRef.current;

      const rawWidth =
        wrapper?.clientWidth ||
        wrapper?.parentElement?.clientWidth ||
        DEFAULT_GAME_WIDTH;

      const nextWidth = Math.max(MIN_GAME_WIDTH, Math.floor(rawWidth - 24));

      gameWidthRef.current = nextWidth;
      setGameWidth(nextWidth);

      const farthestObstacleX = Math.max(
        ...obstaclesRef.current.map((obstacle) => obstacle.x)
      );

      if (farthestObstacleX > nextWidth + 260) {
        obstaclesRef.current = makeObstacles(nextWidth + 120);
      }
    };

    updateSize();

    let resizeObserver: ResizeObserver | null = null;

    if (typeof ResizeObserver !== "undefined" && wrapperRef.current) {
      resizeObserver = new ResizeObserver(updateSize);
      resizeObserver.observe(wrapperRef.current);
    } else {
      resizeTimerRef.current = window.setInterval(updateSize, 250);
    }

    window.addEventListener("resize", updateSize);

    return () => {
      resizeObserver?.disconnect();

      if (resizeTimerRef.current != null) {
        window.clearInterval(resizeTimerRef.current);
        resizeTimerRef.current = null;
      }

      window.removeEventListener("resize", updateSize);
    };
  }, [makeObstacles]);

  useEffect(() => {
    const runImage = new Image();
    runImage.src = dogRunSrc;
    runImageRef.current = runImage;

    const dieImage = new Image();
    dieImage.src = dogDieSrc;
    dieImageRef.current = dieImage;

    const jumpAudio = new Audio(jumpSoundSrc);
    jumpAudio.volume = 0.25;
    jumpAudio.preload = "auto";
    jumpAudioRef.current = jumpAudio;
  }, []);

  useEffect(() => {
    if (!active) {
      if (frameRef.current != null) {
        window.cancelAnimationFrame(frameRef.current);
        frameRef.current = null;
      }

      lastTimeRef.current = 0;
      resetGame();
      return;
    }

    wrapperRef.current?.focus();

    const tick = (time: number) => {
      render(time);
      frameRef.current = window.requestAnimationFrame(tick);
    };

    frameRef.current = window.requestAnimationFrame(tick);

    return () => {
      if (frameRef.current != null) {
        window.cancelAnimationFrame(frameRef.current);
        frameRef.current = null;
      }

      lastTimeRef.current = 0;
    };
  }, [active, render, resetGame]);

  const handleKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    if (
      (event.code === "Space" || event.code === "ArrowUp") &&
      !jumpPressedRef.current
    ) {
      event.preventDefault();

      if (gameOverRef.current) {
        jump();
        return;
      }

      jumpPressedRef.current = true;
      jumpChargeRef.current = 0;
    }
  };

  const handleKeyUp = (event: KeyboardEvent<HTMLDivElement>) => {
    if (event.code === "Space" || event.code === "ArrowUp") {
      event.preventDefault();

      jumpPressedRef.current = false;
      jump();
    }
  };

  if (!active) return null;

  return (
    <div
      ref={wrapperRef}
      tabIndex={0}
      onKeyDown={handleKeyDown}
      onKeyUp={handleKeyUp}
      className="mx-auto mt-10 flex w-full flex-col items-center px-2 outline-none"
    >
      <div className="relative w-full overflow-hidden rounded-2xl border border-slate-700/60 bg-slate-950/30 px-3 py-3 shadow-[0_0_40px_rgba(15,23,42,0.55)]">
        <canvas
          ref={canvasRef}
          width={gameWidth}
          height={GAME_HEIGHT}
          className="block w-full"
          style={{ height: GAME_HEIGHT }}
          onClick={() => wrapperRef.current?.focus()}
        />

        <div className="mt-2 text-center">
          <p className="text-base font-semibold text-slate-200">{title}</p>
          <p className="mt-1 text-sm text-slate-400">{subtitle}</p>

          <div className="mt-4 inline-flex flex-wrap items-center justify-center gap-2 rounded-lg border border-slate-600/70 px-4 py-2 text-sm text-slate-300">
            <span className="rounded border border-slate-500 px-2 py-0.5 font-mono text-xs">
              Space
            </span>
            <span>짧게/길게 점프</span>
            <span className="text-slate-500">|</span>
            <span>점수 {score}</span>
            {gameOver && <span className="text-slate-400">다시 시작 가능</span>}
          </div>
        </div>
      </div>
    </div>
  );
}