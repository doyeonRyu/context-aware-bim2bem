# 원본 TestBuilding.osm을 서울/성남 기후 기준 design day 등으로 보정해 TestBuilding_calibrated.osm을 생성하는 스크립트
from pathlib import Path

import openstudio


BASE_DIR = Path(__file__).resolve().parent
INPUT_OSM = BASE_DIR / "TestBuilding.osm"
OUTPUT_OSM = BASE_DIR / "TestBuilding_calibrated.osm"


def load_model(osm_path: Path) -> openstudio.model.Model:
    loaded = openstudio.osversion.VersionTranslator().loadModel(
        openstudio.path(str(osm_path))
    )
    if not loaded.is_initialized():
        raise RuntimeError(f"OSM 파일을 불러오지 못했습니다: {osm_path}")
    return loaded.get()


def replace_design_days_with_seoul_seongnam(model: openstudio.model.Model) -> None:
    for design_day in model.getDesignDays():
        design_day.remove()

    summer = openstudio.model.DesignDay(model)
    summer.setName("Seoul-Seongnam Ann Clg .4% Condns DB=>MWB")
    summer.setDayType("SummerDesignDay")
    summer.setMonth(7)
    summer.setDayOfMonth(21)
    summer.setMaximumDryBulbTemperature(33.0)
    summer.setDailyDryBulbTemperatureRange(8.4)
    summer.setHumidityIndicatingType("Wetbulb")
    summer.setHumidityIndicatingConditionsAtMaximumDryBulb(25.5)
    summer.setBarometricPressure(101325)
    summer.setWindSpeed(2.4)
    summer.setWindDirection(225)
    summer.setSkyClearness(1.0)
    summer.setRainIndicator(False)
    summer.setSnowIndicator(False)
    summer.setSolarModelIndicator("ASHRAEClearSky")

    winter = openstudio.model.DesignDay(model)
    winter.setName("Seoul-Seongnam Ann Htg 99.6% Condns DB")
    winter.setDayType("WinterDesignDay")
    winter.setMonth(1)
    winter.setDayOfMonth(21)
    winter.setMaximumDryBulbTemperature(-14.7)
    winter.setDailyDryBulbTemperatureRange(0.0)
    winter.setHumidityIndicatingType("Wetbulb")
    winter.setHumidityIndicatingConditionsAtMaximumDryBulb(-14.7)
    winter.setBarometricPressure(101325)
    winter.setWindSpeed(6.9)
    winter.setWindDirection(270)
    winter.setSkyClearness(0.0)
    winter.setRainIndicator(False)
    winter.setSnowIndicator(True)
    winter.setSolarModelIndicator("ASHRAEClearSky")


def main() -> None:
    model = load_model(INPUT_OSM)
    replace_design_days_with_seoul_seongnam(model)

    saved = model.save(openstudio.path(str(OUTPUT_OSM)), True)
    if not saved:
        raise RuntimeError(f"OSM 파일을 저장하지 못했습니다: {OUTPUT_OSM}")

    print(f"입력 OSM: {INPUT_OSM}")
    print("Seoul-Seongnam용 DesignDay 2개를 추가했습니다.")
    print(f"출력 OSM: {OUTPUT_OSM}")


if __name__ == "__main__":
    main()
