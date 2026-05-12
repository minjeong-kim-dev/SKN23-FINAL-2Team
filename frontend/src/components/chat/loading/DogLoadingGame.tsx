// DogLoadingGame.tsx
import React, { useEffect, useRef, useState } from "react";
import dogRunSrc from "../../../assets/sprites/run.png";
import dogDieSrc from "../../../assets/sprites/die.png";

type DogLoadingGameProps = {
  active: boolean;
  title?: string;
  subtitle?: string;
};

const GAME_WIDTH = 760;
const GAME_HEIGHT = 220;
const GROUND_Y = 162;

const DOG_X = 70;
const DOG_RENDER_WIDTH = 64;
const DOG_RENDER_HEIGHT = 64;
const DOG_GROUND_OFFSET = -7;

const SPRITE_FRAME_WIDTH = 32;
const SPRITE_FRAME_HEIGHT = 32;

const RUN_FRAME_COUNT = 4;
const DIE_FRAME_COUNT = 2;

const OBSTACLE_WIDTH = 24;
const OBSTACLE_HEIGHT = 42;

export default function DogLoadingGame({
  active,
  title = "도면을 분석하는 중입니다...",
  subtitle = "기다리는 동안 Space로 강아지를 점프시킬 수 있습니다.",
}: DogLoadingGameProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const wrapperRef = useRef<HTMLDivElement | null>(null);

  const runImageRef = useRef<HTMLImageElement | null>(null);
  const dieImageRef = useRef<HTMLImageElement | null>(null);

  const animationRef = useRef<number | null>(null);
  const lastTimeRef = useRef<number>(0);

  const dogYRef = useRef(GROUND_Y - DOG_RENDER_HEIGHT - DOG_GROUND_OFFSET);
  const velocityYRef = useRef(0);
  const isJumpingRef = useRef(false);

  const obstacleXRef = useRef(GAME_WIDTH);
  const speedRef = useRef(280);
  const scoreRef = useRef(0);

  const [score, setScore] = useState(0);
  const [gameOver, setGameOver] = useState(false);
  const gameOverRef = useRef(false);

  const getDogGroundY = () => {
    return GROUND_Y - DOG_RENDER_HEIGHT - DOG_GROUND_OFFSET;
  };

  const resetGame = () => {
    dogYRef.current = getDogGroundY();
    velocityYRef.current = 0;
    isJumpingRef.current = false;
    obstacleXRef.current = GAME_WIDTH;
    speedRef.current = 280;
    scoreRef.current = 0;
    setScore(0);
    setGameOver(false);
    gameOverRef.current = false;
  };

  const jump = () => {
    if (!active) return;

    if (gameOverRef.current) {
      resetGame();
      return;
    }

    if (!isJumpingRef.current) {
      velocityYRef.current = -420;
      isJumpingRef.current = true;
    }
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
      if (!image || !image.complete) return;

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
    if (!image || !image.complete) return;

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
    y: number
  ) => {
    ctx.save();
    ctx.fillStyle = "#9ca3af";

    ctx.fillRect(x + 8, y, 8, OBSTACLE_HEIGHT);
    ctx.fillRect(x + 4, y + 10, 16, 8);
    ctx.fillRect(x + 2, y + 20, 5, 12);
    ctx.fillRect(x + 17, y + 20, 5, 12);
    ctx.fillRect(x + 5, y + OBSTACLE_HEIGHT - 5, 14, 5);

    ctx.restore();
  };

  const drawCloud = (
    ctx: CanvasRenderingContext2D,
    x: number,
    y: number
  ) => {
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

  const drawGround = (ctx: CanvasRenderingContext2D, time: number) => {
    ctx.save();

    ctx.strokeStyle = "rgba(209, 213, 219, 0.75)";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(0, GROUND_Y);
    ctx.lineTo(GAME_WIDTH, GROUND_Y);
    ctx.stroke();

    ctx.fillStyle = "rgba(209, 213, 219, 0.55)";
    const offset = (time / 20) % 28;

    for (let i = -offset; i < GAME_WIDTH; i += 28) {
      ctx.fillRect(i, GROUND_Y + 13, 4, 3);
    }

    ctx.restore();
  };

  const checkCollision = () => {
    const dogLeft = DOG_X + 18;
    const dogRight = DOG_X + DOG_RENDER_WIDTH - 12;
    const dogTop = dogYRef.current + 20;
    const dogBottom = dogYRef.current + DOG_RENDER_HEIGHT - 8;

    const obstacleLeft = obstacleXRef.current;
    const obstacleRight = obstacleXRef.current + OBSTACLE_WIDTH;
    const obstacleTop = GROUND_Y - OBSTACLE_HEIGHT;
    const obstacleBottom = GROUND_Y;

    return (
      dogRight > obstacleLeft &&
      dogLeft < obstacleRight &&
      dogBottom > obstacleTop &&
      dogTop < obstacleBottom
    );
  };

  const render = (time: number) => {
    const canvas = canvasRef.current;
    const ctx = canvas?.getContext("2d");

    if (!canvas || !ctx || !active) return;

    if (!lastTimeRef.current) {
      lastTimeRef.current = time;
    }

    const delta = Math.min((time - lastTimeRef.current) / 1000, 0.033);
    lastTimeRef.current = time;

    ctx.clearRect(0, 0, GAME_WIDTH, GAME_HEIGHT);

    ctx.fillStyle = "rgba(209, 213, 219, 0.5)";
    ctx.fillRect(105, 42, 3, 3);
    ctx.fillRect(270, 72, 3, 3);
    ctx.fillRect(410, 38, 3, 3);
    ctx.fillRect(535, 68, 3, 3);
    ctx.fillRect(690, 50, 3, 3);

    drawCloud(ctx, 590, 48);
    drawGround(ctx, time);

    if (!gameOverRef.current) {
      velocityYRef.current += 1450 * delta;
      dogYRef.current += velocityYRef.current * delta;

      if (dogYRef.current >= getDogGroundY()) {
        dogYRef.current = getDogGroundY();
        velocityYRef.current = 0;
        isJumpingRef.current = false;
      }

      obstacleXRef.current -= speedRef.current * delta;

      if (obstacleXRef.current < -OBSTACLE_WIDTH) {
        obstacleXRef.current = GAME_WIDTH + 140 + Math.random() * 260;
        scoreRef.current += 1;
        speedRef.current = Math.min(speedRef.current + 12, 520);
        setScore(scoreRef.current);
      }

      if (checkCollision()) {
        gameOverRef.current = true;
        setGameOver(true);
      }
    }

    drawDog(ctx, DOG_X, dogYRef.current, time);
    drawObstacle(ctx, obstacleXRef.current, GROUND_Y - OBSTACLE_HEIGHT);

    ctx.fillStyle = "rgba(229, 231, 235, 0.9)";
    ctx.font = "14px monospace";
    ctx.fillText(`SCORE ${scoreRef.current}`, GAME_WIDTH - 110, 26);

    if (gameOverRef.current) {
      ctx.fillStyle = "rgba(0, 0, 0, 0.45)";
      ctx.fillRect(0, 0, GAME_WIDTH, GAME_HEIGHT);

      ctx.fillStyle = "#e5e7eb";
      ctx.font = "20px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("충돌했습니다", GAME_WIDTH / 2, 92);

      ctx.font = "14px sans-serif";
      ctx.fillStyle = "#9ca3af";
      ctx.fillText("Space를 누르면 다시 시작합니다", GAME_WIDTH / 2, 122);
      ctx.textAlign = "start";
    }

    animationRef.current = requestAnimationFrame(render);
  };

  useEffect(() => {
    const runImage = new Image();
    runImage.src = dogRunSrc;
    runImageRef.current = runImage;

    const dieImage = new Image();
    dieImage.src = dogDieSrc;
    dieImageRef.current = dieImage;
  }, []);

  useEffect(() => {
    if (!active) {
      if (animationRef.current) {
        cancelAnimationFrame(animationRef.current);
      }

      animationRef.current = null;
      lastTimeRef.current = 0;
      resetGame();
      return;
    }

    wrapperRef.current?.focus();
    animationRef.current = requestAnimationFrame(render);

    return () => {
      if (animationRef.current) {
        cancelAnimationFrame(animationRef.current);
      }

      animationRef.current = null;
      lastTimeRef.current = 0;
    };
  }, [active]);

  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.code === "Space" || event.code === "ArrowUp") {
      event.preventDefault();
      jump();
    }
  };

  if (!active) return null;

  return (
    <div
      ref={wrapperRef}
      tabIndex={0}
      onKeyDown={handleKeyDown}
      className="mx-auto mt-10 flex w-full max-w-[820px] flex-col items-center outline-none"
    >
      <div className="relative w-full overflow-hidden rounded-2xl border border-slate-700/60 bg-slate-950/30 px-6 py-5 shadow-[0_0_40px_rgba(15,23,42,0.55)]">
        <canvas
          ref={canvasRef}
          width={GAME_WIDTH}
          height={GAME_HEIGHT}
          className="mx-auto h-[220px] w-full max-w-[760px]"
          onClick={() => wrapperRef.current?.focus()}
        />

        <div className="mt-2 text-center">
          <p className="text-base font-semibold text-slate-200">{title}</p>
          <p className="mt-1 text-sm text-slate-400">{subtitle}</p>

          <div className="mt-4 inline-flex items-center gap-2 rounded-lg border border-slate-600/70 px-4 py-2 text-sm text-slate-300">
            <span className="rounded border border-slate-500 px-2 py-0.5 font-mono text-xs">
              Space
            </span>
            <span>점프</span>
            <span className="text-slate-500">|</span>
            <span>점수 {score}</span>
            {gameOver && <span className="text-slate-400">다시 시작 가능</span>}
          </div>
        </div>
      </div>
    </div>
  );
}