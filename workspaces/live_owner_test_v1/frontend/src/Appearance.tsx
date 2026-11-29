import {useLayoutEffect,useState} from 'react'
export type Appearance='default'|'linear'
const key='ledgerguard-appearance-v1'
export function useAppearance(){
 const [theme,setTheme]=useState<Appearance>(()=>{try{return localStorage.getItem(key)==='linear'?'linear':'default'}catch{return 'default'}})
 useLayoutEffect(()=>{document.documentElement.dataset.theme=theme;try{localStorage.setItem(key,theme)}catch{}},[theme])
 return [theme,setTheme] as const
}
export default function AppearanceControl({theme,onChange}:{theme:Appearance;onChange:(t:Appearance)=>void}){
 return <label className="appearance-control">外观<select aria-label="外观" value={theme} onChange={e=>onChange(e.target.value as Appearance)}><option value="default">默认工作台</option><option value="linear">Linear 暗色</option></select></label>
}
