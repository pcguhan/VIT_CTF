import { BrandLogoContent } from '../BrandLogo';

export function Logo({ className = '', ...props }) {
  return <span {...props} className={`ca-brand ${className}`.trim()} role="img" aria-label="CyberArena">
    <BrandLogoContent />
  </span>;
}

export function BrandMark({ height = 32, className = '', ...props }) {
  return <img {...props} src={`${import.meta.env.BASE_URL}favicon.svg`} alt="VIT" width={height} height={height} className={`ca-brand-mark ${className}`.trim()} />;
}

export default Logo;
