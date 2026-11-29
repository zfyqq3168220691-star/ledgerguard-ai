import { createRoot } from 'react-dom/client'
import ProductCasePreview from './ProductCasePreview'
import ProductWorkflowPreview from './ProductWorkflowPreview'
import './style.css'
import './investigation.css'
import './theme.css'
import './business.css'

const view = new URLSearchParams(location.search).get('view')
const preview = view === 'workflow' || view === 'collaboration'
  ? <ProductWorkflowPreview collaboration={view === 'collaboration'} />
  : <ProductCasePreview />
createRoot(document.getElementById('root')!).render(preview)
