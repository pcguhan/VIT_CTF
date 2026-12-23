import { Link } from 'react-router-dom';
import '../styles/brand.css';

export function BrandLogoContent({ tag = 'VIT CHENNAI' }) {
  return <>
    <span className="ca-brand__mark">
      <img src={`${import.meta.env.BASE_URL}vit-logo.webp`} alt="VIT" width="34" height="34" />
    </span>
    <span className="ca-brand__divider" aria-hidden="true" />
    <span className="ca-brand__text">
      <span className="ca-brand__word">
        <span className="lt">cyber</span><span className="bd">arena</span>
        <i className="ca-brand__cursor" aria-hidden="true" />
      </span>
      {tag && <span className="ca-brand__tag">{tag}</span>}
    </span>
  </>;
}

export default function BrandLogo({ to = '/', tag = 'VIT CHENNAI', className = '' }) {
  return <Link className={`ca-brand ${className}`.trim()} to={to} aria-label="CyberArena home">
    <BrandLogoContent tag={tag} />
  </Link>;
}
