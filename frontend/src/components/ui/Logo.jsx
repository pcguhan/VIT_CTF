import wordmarkNavy from '../../assets/brand/wordmark-navy.png';
import wordmarkLight from '../../assets/brand/wordmark-light.png';
import { useColorMode } from '../../lib/colorMode';

export function Logo({ height = 32, className = '', style, ...props }) {
  const { mode } = useColorMode();

  return (
    <span
      {...props}
      className={`ca-logo ${className}`.trim()}
      style={{ '--ca-logo-height': typeof height === 'number' ? `${height}px` : height, ...style }}
    >
      <img className="ca-logo-light" src={wordmarkNavy} alt="CyberArena" aria-hidden={mode === 'dark'} width={1559} height={280} />
      <img className="ca-logo-dark" src={wordmarkLight} alt="CyberArena" aria-hidden={mode !== 'dark'} width={1559} height={280} />
    </span>
  );
}

export function BrandMark({ height = 32, className = '', ...props }) {
  return (
    <svg
      role="img"
      aria-label="CyberArena"
      {...props}
      className={`ca-brand-mark ${className}`.trim()}
      height={height}
      viewBox="0 0 640 560"
    >
      <path
        fill="currentColor"
        fillRule="evenodd"
        d="M0 0H256V80H0zM0 96H384V240H0zM0 256H512V400H0zM0 416H640V560H0zM48 24h32v32h-32zM176 24h32v32h-32zM32 220V168a32 32 0 0 1 64 0V220zM160 220V168a32 32 0 0 1 64 0V220zM288 220V168a32 32 0 0 1 64 0V220zM32 380V328a32 32 0 0 1 64 0V380zM160 380V328a32 32 0 0 1 64 0V380zM288 380V328a32 32 0 0 1 64 0V380zM416 380V328a32 32 0 0 1 64 0V380zM32 560V488a32 32 0 0 1 64 0V560zM160 560V488a32 32 0 0 1 64 0V560zM416 560V488a32 32 0 0 1 64 0V560zM544 560V488a32 32 0 0 1 64 0V560zM288 560V488a32 32 0 0 1 64 0V560z"
      />
      <path fill="var(--ca-edge)" d="M288 560V488a32 32 0 0 1 64 0V560z" />
    </svg>
  );
}

export default Logo;
