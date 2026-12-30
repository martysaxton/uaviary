// AirSim's multirotor physics and its PX4 link, without Unreal.
//
// The clock, the physics steps and the PX4 link are AirSim's own, set up the way its Unreal plugin does, so a
// pilot flies the same vehicle through the same API. The only obstacle is flat ground at the starting height.
//
// usage: uaviary-headless SETTINGS.json
//
// Runs until standard input closes. AirSim's messages go to standard output, one per line.

#include "common/AirSimSettings.hpp"
#include "common/ClockFactory.hpp"
#include "common/SteppableClock.hpp"
#include "common/ScalableClock.hpp"
#include "physics/FastPhysicsEngine.hpp"
#include "physics/PhysicsWorld.hpp"
#include "sensors/SensorFactory.hpp"
#include "vehicles/multirotor/MultiRotorParamsFactory.hpp"
#include "vehicles/multirotor/MultiRotorPhysicsBody.hpp"
#include "vehicles/multirotor/api/MultirotorRpcLibServer.hpp"
#include "api.hpp"

#include <atomic>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>

using namespace msr::airlib;

namespace
{
std::mutex output_mutex;

void say(const std::string& message)
{
    std::lock_guard<std::mutex> guard(output_mutex);
    std::cout << message << std::endl;
}

// What the plugin's MultirotorPawnSimApi does for the physics world, without the Unreal pawn:
// resetting it resets the vehicle's state, the PX4 interface and then the body, and each
// tick moves the environment (air pressure, gravity, magnetic field) to where the vehicle is.
class Vehicle : public UpdatableObject
{
public:
    Vehicle(MultiRotorParams* params, MultirotorApiBase* api, Kinematics* kinematics, Environment* environment)
        : api_(api), kinematics_(kinematics), environment_(environment), body_(params, api, kinematics, environment)
    {
        api_->setSimulatedGroundTruth(&kinematics_->getState(), environment_);
    }

    void update(float delta = 0) override
    {
        UpdatableObject::update(delta);
        environment_->setPosition(kinematics_->getPose().position);
        environment_->update(delta);
        reportGround();
        body_.update(delta);
    }

    UpdatableObject* getPhysicsBody() override
    {
        return body_.getPhysicsBody();
    }

protected:
    void resetImplementation() override
    {
        // The order of PawnSimApi::resetImplementation and MultirotorPawnSimApi::resetImplementation.
        kinematics_->reset();
        environment_->reset();
        api_->reset();
        body_.reset();
        // Start at rest on the ground, as a pawn placed on a level does.
        ground_z_ = kinematics_->getPose().position.z();
        body_.setGrounded(true);
    }

private:
    // Unreal reports a collision whenever the vehicle touches the ground; here the ground is
    // flat at the starting height (north-east-down, so larger z is lower).
    void reportGround()
    {
        const Vector3r position = kinematics_->getPose().position;
        if (body_.isGrounded() || position.z() < ground_z_)
            return;
        const Vector3r on_ground(position.x(), position.y(), ground_z_);
        body_.setCollisionInfo(CollisionInfo(true, Vector3r(0, 0, -1), on_ground, on_ground, position.z() - ground_z_,
                                             ClockFactory::get()->nowNanos(), "ground", 0));
    }

    real_T ground_z_ = 0;
    MultirotorApiBase* api_;
    Kinematics* kinematics_;
    Environment* environment_;
    MultiRotorPhysicsBody body_;
};

// The plugin's clock choice for a multirotor (SimModeWorldMultiRotor::setupClockSpeed).
uint64_t setupClock(const AirSimSettings& settings, uint64_t physics_period_ns)
{
    float clock_speed = settings.clock_speed;
    if (settings.clock_type == "ScalableClock") {
        ClockFactory::get(std::make_shared<ScalableClock>(clock_speed == 1 ? 1 : 1 / clock_speed));
    }
    else if (settings.clock_type == "SteppableClock") {
        if (clock_speed >= 1) {
            ClockFactory::get(std::make_shared<SteppableClock>(static_cast<TTimeDelta>(physics_period_ns * 1E-9)));
            physics_period_ns = physics_period_ns / static_cast<long long>(clock_speed);
        }
        else {
            ClockFactory::get(std::make_shared<SteppableClock>(
                static_cast<TTimeDelta>(physics_period_ns * 1E-9 * clock_speed)));
        }
    }
    else
        throw std::invalid_argument("clock_type " + settings.clock_type + " is not recognized");
    return physics_period_ns;
}
}

int main(int argc, char** argv)
{
    if (argc != 2) {
        std::cerr << "usage: uaviary-headless SETTINGS.json" << std::endl;
        return 2;
    }
    try {
        std::ifstream file(argv[1]);
        if (!file) throw std::runtime_error(std::string("cannot read ") + argv[1]);
        std::stringstream text;
        text << file.rdbuf();
        AirSimSettings::initializeSettings(text.str());
        auto& settings = AirSimSettings::singleton();
        settings.load([] { return std::string("Multirotor"); });
        for (const auto& message : settings.warning_messages)
            say("settings: " + message);
        if (!settings.error_messages.empty())
            throw std::runtime_error("settings: " + settings.error_messages.front());
        if (settings.vehicles.size() != 1)
            throw std::runtime_error("the headless simulator flies exactly one vehicle");

        const std::string name = settings.vehicles.begin()->first;
        const AirSimSettings::VehicleSetting* vehicle_setting = settings.getVehicleSetting(name);
        uint64_t period_ns = setupClock(settings, 3000000ULL); // SimModeWorldBase::physics_loop_period_
        // The real time to wait between steps can differ from the simulated step.
        if (settings.physics_wall_period_ns >= 0)
            period_ns = static_cast<uint64_t>(settings.physics_wall_period_ns);
        auto params = MultiRotorParamsFactory::createConfig(vehicle_setting, std::make_shared<SensorFactory>());
        auto api = params->createMultirotorApi();

        Kinematics::State initial_kinematics = Kinematics::State::zero();
        if (!std::isnan(vehicle_setting->rotation.yaw)) // degrees clockwise from north
            initial_kinematics.pose.orientation = VectorMath::toQuaternion(0.0f, 0.0f, vehicle_setting->rotation.yaw * M_PIf / 180.0f);
        Kinematics kinematics(initial_kinematics);
        Environment::State initial_environment;
        initial_environment.position = initial_kinematics.pose.position;
        initial_environment.geo_point = settings.origin_geopoint.home_geo_point;
        Environment environment(initial_environment);

        Vehicle vehicle(params.get(), api.get(), &kinematics, &environment);
        std::vector<UpdatableObject*> bodies = { &vehicle };
        PhysicsWorld world(std::unique_ptr<PhysicsEngineBase>(new FastPhysicsEngine()), bodies, period_ns);

        uaviary::WorldApi world_api(world, name, text.str());
        uaviary::VehicleApi vehicle_api(world, kinematics, environment, name);
        ApiProvider provider(&world_api);
        provider.insert_or_assign(name, api.get(), &vehicle_api);
        provider.makeDefaultVehicle(name);
        MultirotorRpcLibServer server(&provider, "127.0.0.1", static_cast<uint16_t>(settings.api_port));
        server.start(false, 6);
        say("listening on 127.0.0.1:" + std::to_string(settings.api_port));

        std::atomic<bool> running{ true };
        std::thread status([&] {
            std::vector<std::string> messages;
            while (running) {
                api->getStatusMessages(messages);
                for (const auto& message : messages)
                    say(message);
                messages.clear();
                std::this_thread::sleep_for(std::chrono::milliseconds(20));
            }
        });

        std::string line;
        while (std::getline(std::cin, line)) {
        }
        running = false;
        status.join();
        server.stop();
        world.stopAsyncUpdator();
        // The PX4 link's threads do not always end cleanly, so leave without running destructors.
        std::cout.flush();
        std::_Exit(0);
    }
    catch (const std::exception& error) {
        std::cerr << error.what() << std::endl;
        std::_Exit(1);
    }
}
